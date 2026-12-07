"""Tests for PYQ two-tier permissions, zero-PDF extraction, analyzer, and DOCX export."""

from __future__ import annotations

import io
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from content.models import Book, Chapter, Question, Topic
from pyq.models import PastPaperDocument, PyqAnalysisReport, PyqReportStatus, PyqSourceType
from pyq.services.analyzer import _select_topic_visual_aids
from schools.models import School
from users.capability_defaults import (
    grant_school_admin_defaults,
    grant_student_defaults,
    grant_super_admin_defaults,
    grant_teacher_defaults,
)
from users.models import CapabilityName

User = get_user_model()


class PyqSystemTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.school_enabled = School.objects.create(
            name="Apex Academy",
            pyq_analysis_enabled=True,
        )
        self.school_disabled = School.objects.create(
            name="Basic School",
            pyq_analysis_enabled=False,
        )

        self.superadmin = User.objects.create_user(
            username="sa_pyq",
            password="password123",
            email="sa@example.com",
            mobile_number="+919876543210",
            role="Super Admin",
        )
        grant_super_admin_defaults(self.superadmin)

        self.schooladmin = User.objects.create_user(
            username="admin_apex",
            password="password123",
            email="admin@apex.edu",
            mobile_number="+919876543211",
            school=self.school_enabled,
            role="School Admin",
        )
        grant_school_admin_defaults(self.schooladmin)

        self.teacher = User.objects.create_user(
            username="teacher_apex",
            password="password123",
            email="teacher@apex.edu",
            mobile_number="+919876543212",
            school=self.school_enabled,
            role="Teacher",
        )
        grant_teacher_defaults(self.teacher)

        self.student = User.objects.create_user(
            username="student_apex",
            password="password123",
            email="student@apex.edu",
            mobile_number="+919876543213",
            school=self.school_enabled,
            role="Student",
        )
        grant_student_defaults(self.student)

        self.teacher_disabled = User.objects.create_user(
            username="teacher_basic",
            password="password123",
            email="t@basic.edu",
            mobile_number="+919876543214",
            school=self.school_disabled,
            role="Teacher",
        )
        grant_teacher_defaults(self.teacher_disabled)

    def test_two_tier_school_and_role_permissions(self):
        # 1. Initially, teacher has neither VIEW nor MANAGE until School Admin grants it
        self.client.force_authenticate(self.teacher)
        resp = self.client.get("/api/pyq/papers/")
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

        # 2. School Admin sets policy to TEACHERS ONLY
        self.client.force_authenticate(self.schooladmin)
        resp = self.client.post(
            f"/api/schools/{self.school_enabled.id}/pyq-policy/",
            {"audience": "TEACHERS"},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertTrue(resp.data["teachers"])
        self.assertFalse(resp.data["students"])

        # Teacher can now access, Student still blocked
        self.teacher.refresh_from_db()
        self.student.refresh_from_db()
        self.assertTrue(self.teacher.has_capability(CapabilityName.MANAGE_PYQ_PAPERS))
        self.assertFalse(self.student.has_capability(CapabilityName.VIEW_PYQ_INSIGHTS))

        self.client.force_authenticate(self.teacher)
        self.assertEqual(self.client.get("/api/pyq/papers/").status_code, status.HTTP_200_OK)

        self.client.force_authenticate(self.student)
        self.assertEqual(self.client.get("/api/pyq/reports/").status_code, status.HTTP_403_FORBIDDEN)

        # 3. School Admin switches to STUDENTS ONLY
        self.client.force_authenticate(self.schooladmin)
        resp = self.client.post(
            f"/api/schools/{self.school_enabled.id}/pyq-policy/",
            {"audience": "STUDENTS"},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertFalse(resp.data["teachers"])
        self.assertTrue(resp.data["students"])

        self.client.force_authenticate(self.student)
        self.assertEqual(self.client.get("/api/pyq/reports/").status_code, status.HTTP_200_OK)

        # 4. School with pyq_analysis_enabled=False cannot set policy
        self.client.force_authenticate(self.superadmin)
        resp = self.client.post(
            f"/api/schools/{self.school_disabled.id}/pyq-policy/",
            {"audience": "BOTH"},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    @patch("pyq.services.llm_client.call_gemini_json", return_value=None)
    def test_zero_pdf_upload_analysis_textbook_enrichment_and_docx(self, _mock_llm):
        # Enable BOTH for Apex Academy
        self.client.force_authenticate(self.schooladmin)
        self.client.post(
            f"/api/schools/{self.school_enabled.id}/pyq-policy/",
            {"audience": "BOTH"},
            format="json",
        )

        # Seed matching textbook in content app
        book = Book.objects.create(title="NCERT Science Class 10", board="CBSE", subject="Science", grade="10")
        chap = Chapter.objects.create(book=book, title="Electricity", chapter_order=1)
        topic = Topic.objects.create(chapter=chap, name="Ohm's Law")
        Question.objects.create(
            topic=topic,
            question_text="State Ohm's law and write its mathematical expression.",
            question_type="SHORT_ANSWER",
            marks=2,
            difficulty="EASY",
            learner_level="BEGINNER",
            correct_answer="At constant temperature, V = IR where R is resistance.",
        )

        # Teacher uploads 2 past-year TXT/DOCX/PDF-like papers via batch upload (no binary saved)
        self.client.force_authenticate(self.teacher)
        f1 = SimpleUploadedFile(
            "CBSE_2022_Science.txt",
            b"1. State Ohm's Law and draw V-I graph. [3 marks]\n2. Define electric power and SI unit. [2 marks]",
            content_type="text/plain",
        )
        f2 = SimpleUploadedFile(
            "CBSE_2024_Science.txt",
            b"1. State Ohm's Law and establish relation between V and I. [3 marks]\n2. What is resistivity? [1 mark]",
            content_type="text/plain",
        )
        upload_resp = self.client.post(
            "/api/pyq/papers/upload-batch/",
            {
                "board": "CBSE",
                "standard": 10,
                "subject": "Science",
                "medium": "English",
                "files": [f1, f2],
            },
            format="multipart",
        )
        self.assertEqual(upload_resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(upload_resp.data["created_count"], 2)
        self.assertEqual(PastPaperDocument.objects.count(), 2)

        # Run analysis with textbook enrichment
        analyze_resp = self.client.post(
            "/api/pyq/reports/analyze/",
            {
                "board": "CBSE",
                "standard": 10,
                "subject": "Science",
                "medium": "English",
                "include_global_stock": True,
                "enrich_with_textbook": True,
            },
            format="json",
        )
        self.assertEqual(analyze_resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(analyze_resp.data["papers_analyzed_count"], 2)
        self.assertTrue(analyze_resp.data["textbook_enriched"])
        self.assertGreaterEqual(len(analyze_resp.data["topic_stats_json"]), 1)
        self.assertGreaterEqual(len(analyze_resp.data["summary_notes_json"]), 1)
        self.assertGreaterEqual(len(analyze_resp.data["repeated_clusters_json"]), 1)

        report_id = analyze_resp.data["id"]

        # Export DOCX
        docx_resp = self.client.get(f"/api/pyq/reports/{report_id}/export-docx/")
        self.assertEqual(docx_resp.status_code, status.HTTP_200_OK)
        self.assertIn(
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            docx_resp["Content-Type"],
        )
        self.assertGreater(len(docx_resp.content), 1000)

        # Student sees PUBLISHED report, but NOT DRAFT report
        self.client.force_authenticate(self.student)
        list_resp = self.client.get("/api/pyq/reports/")
        self.assertEqual(len(list_resp.data), 1)

        self.client.force_authenticate(self.teacher)
        self.client.patch(
            f"/api/pyq/reports/{report_id}/",
            {"status": PyqReportStatus.DRAFT},
            format="json",
        )

        self.client.force_authenticate(self.student)
        self.assertEqual(len(self.client.get("/api/pyq/reports/").data), 0)
        # Student cannot upload or analyze
        self.assertEqual(
            self.client.post("/api/pyq/reports/analyze/", {}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def _enable_pyq_both(self):
        self.client.force_authenticate(self.schooladmin)
        resp = self.client.post(
            f"/api/schools/{self.school_enabled.id}/pyq-policy/",
            {"audience": "BOTH"},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

    @patch("pyq.services.llm_client.call_gemini_json", return_value=None)
    @patch("content_ingestion.storage.drive_client.GoogleDriveClient.delete_file", return_value=True)
    @patch("content_ingestion.storage.drive_client.GoogleDriveClient.upload_bytes")
    @patch("content_ingestion.storage.drive_client.GoogleDriveClient.is_configured", return_value=True)
    def test_digital_pdf_visual_extraction_drive_upload_and_delete(
        self,
        _mock_drive_cfg,
        mock_upload_bytes,
        mock_delete_file,
        _mock_gemini,
    ):
        import pymupdf

        self._enable_pyq_both()

        def _fake_upload(data_bytes, destination_name, mime_type="image/png", **kwargs):
            return {
                "file_id": f"drv_{destination_name}",
                "web_view_link": f"https://drive.google.com/file/d/drv_{destination_name}/view",
                "direct_url": f"https://drive.google.com/uc?export=view&id=drv_{destination_name}",
            }

        mock_upload_bytes.side_effect = _fake_upload

        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        page.insert_text((50, 70), "1. Draw the circuit diagram for Ohm's Law and verify V = IR cleanly. [3 marks]", fontsize=12)
        page.insert_text((50, 92), "2. Define electric resistance and write its SI unit with clear calculation steps. [2 marks]", fontsize=12)
        shape = page.new_shape()
        shape.draw_rect(pymupdf.Rect(80, 120, 280, 260))
        shape.draw_line(pymupdf.Point(80, 190), pymupdf.Point(280, 190))
        shape.finish(color=(0, 0, 0), width=1.5)
        shape.commit()
        pdf_bytes = doc.tobytes()
        doc.close()

        self.client.force_authenticate(self.teacher)
        pdf_file = SimpleUploadedFile(
            "CBSE_2023_Science.pdf",
            pdf_bytes,
            content_type="application/pdf",
        )
        resp = self.client.post(
            "/api/pyq/papers/upload-batch/",
            {
                "board": "CBSE",
                "standard": 10,
                "subject": "Science",
                "medium": "English",
                "files": [pdf_file],
            },
            format="multipart",
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp.data["created_count"], 1)
        paper_data = resp.data["papers"][0]
        self.assertGreaterEqual(paper_data["extraction_metadata"]["visual_count"], 1)
        self.assertTrue(paper_data["extraction_metadata"]["visual_assets"][0]["drive_file_id"].startswith("drv_"))
        self.assertGreaterEqual(mock_upload_bytes.call_count, 1)

        paper_id = paper_data["id"]
        detail_resp = self.client.get(f"/api/pyq/papers/{paper_id}/")
        self.assertEqual(detail_resp.status_code, status.HTTP_200_OK)
        self.assertIn("visual_assets", detail_resp.data["extraction_metadata"])

        del_resp = self.client.delete(f"/api/pyq/papers/{paper_id}/")
        self.assertEqual(del_resp.status_code, status.HTTP_204_NO_CONTENT)
        self.assertGreaterEqual(mock_delete_file.call_count, 1)

    @patch("pyq.services.llm_client.call_gemini_json", return_value=None)
    def test_selective_visual_aids_only_on_important_topics(self, _mock_gemini):
        self._enable_pyq_both()
        # Verify unit contract of selective visual selection + end-to-end report filtering
        candidates = [
            {
                "url": "https://drive.google.com/uc?export=view&id=v1",
                "caption": "Ohm's Law Circuit Diagram",
                "type": "diagram",
                "exam_year": 2023,
            },
            {
                "url": "https://drive.google.com/uc?export=view&id=v2",
                "caption": "V-I Graph",
                "type": "graph",
                "exam_year": 2024,
            },
            {
                "url": "https://drive.google.com/uc?export=view&id=v3",
                "caption": "Third Extra Diagram",
                "type": "diagram",
                "exam_year": 2024,
            },
        ]
        high_aids = _select_topic_visual_aids(
            {"topic_name": "Ohm's Law", "priority": "HIGH"},
            topic_visual_candidates=candidates,
            textbook_ctx={},
            enrich_with_textbook=False,
        )
        low_aids = _select_topic_visual_aids(
            {"topic_name": "Rare Footnote", "priority": "LOW"},
            topic_visual_candidates=candidates,
            textbook_ctx={},
            enrich_with_textbook=False,
        )
        self.assertEqual(len(high_aids), 2)
        self.assertEqual(low_aids, [])

        # Also test full analyze pipeline attaches visual_aids selectively by priority
        common_meta = {
            "visual_assets": [
                {
                    "asset_id": "v_high",
                    "page": 1,
                    "type": "diagram",
                    "caption": "Circuit",
                    "url": "https://drive.google.com/uc?export=view&id=v_high",
                },
                {
                    "asset_id": "v_low",
                    "page": 1,
                    "type": "table",
                    "caption": "Low Topic Table",
                    "url": "https://drive.google.com/uc?export=view&id=v_low",
                },
            ]
        }
        PastPaperDocument.objects.create(
            school=self.school_enabled,
            uploaded_by=self.teacher,
            source_type=PyqSourceType.SCHOOL_UPLOAD,
            title="Science 2022",
            board="CBSE",
            standard=10,
            subject="Science",
            medium="English",
            exam_year=2022,
            content_hash="h_2022_sel",
            question_count=2,
            total_marks=10,
            extraction_metadata=common_meta,
            questions_json=[
                {
                    "question_no": "1",
                    "question_text": "State Ohm's Law.",
                    "marks": 10,
                    "question_type": "LONG_ANSWER",
                    "topic_name": "Ohm's Law",
                    "concept_tag": "ohms_law",
                    "visual_refs": ["v_high"],
                },
                {
                    "question_no": "2",
                    "question_text": "One minor fact.",
                    "marks": 1,
                    "question_type": "SHORT_ANSWER",
                    "topic_name": "Minor Topic",
                    "concept_tag": "minor",
                    "visual_refs": ["v_low"],
                },
            ],
        )
        PastPaperDocument.objects.create(
            school=self.school_enabled,
            uploaded_by=self.teacher,
            source_type=PyqSourceType.SCHOOL_UPLOAD,
            title="Science 2023",
            board="CBSE",
            standard=10,
            subject="Science",
            medium="English",
            exam_year=2023,
            content_hash="h_2023_sel",
            question_count=1,
            total_marks=10,
            extraction_metadata=common_meta,
            questions_json=[
                {
                    "question_no": "1",
                    "question_text": "Establish V=IR using Ohm's Law.",
                    "marks": 10,
                    "question_type": "LONG_ANSWER",
                    "topic_name": "Ohm's Law",
                    "concept_tag": "ohms_law",
                    "visual_refs": ["v_high"],
                },
            ],
        )
        PastPaperDocument.objects.create(
            school=self.school_enabled,
            uploaded_by=self.teacher,
            source_type=PyqSourceType.SCHOOL_UPLOAD,
            title="Science 2024",
            board="CBSE",
            standard=10,
            subject="Science",
            medium="English",
            exam_year=2024,
            content_hash="h_2024_sel",
            question_count=1,
            total_marks=10,
            extraction_metadata=common_meta,
            questions_json=[
                {
                    "question_no": "1",
                    "question_text": "Plot V vs I graph for Ohm's Law.",
                    "marks": 10,
                    "question_type": "LONG_ANSWER",
                    "topic_name": "Ohm's Law",
                    "concept_tag": "ohms_law",
                    "visual_refs": ["v_high"],
                },
            ],
        )

        self.client.force_authenticate(self.teacher)
        resp = self.client.post(
            "/api/pyq/reports/analyze/",
            {
                "board": "CBSE",
                "standard": 10,
                "subject": "Science",
                "medium": "English",
                "include_global_stock": False,
                "enrich_with_textbook": False,
            },
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        notes_by_topic = {n["topic_name"]: n for n in resp.data["summary_notes_json"]}
        self.assertEqual(notes_by_topic["Ohm's Law"]["priority"], "HIGH")
        self.assertEqual(len(notes_by_topic["Ohm's Law"].get("visual_aids", [])), 1)
        self.assertEqual(notes_by_topic["Minor Topic"]["priority"], "LOW")
        self.assertEqual(notes_by_topic["Minor Topic"].get("visual_aids", []), [])

    @patch("pyq.services.llm_client.call_gemini_parts_with_status")
    @patch("content_ingestion.storage.drive_client.GoogleDriveClient.upload_bytes")
    @patch("content_ingestion.storage.drive_client.GoogleDriveClient.is_configured", return_value=True)
    def test_mobile_photo_combine_images_batch_upload(
        self,
        _mock_drive_cfg,
        mock_upload_bytes,
        mock_gemini_parts,
    ):
        from PIL import Image

        self._enable_pyq_both()

        mock_upload_bytes.return_value = {
            "file_id": "drv_photo_1",
            "web_view_link": "https://drive.google.com/file/d/drv_photo_1/view",
            "direct_url": "https://drive.google.com/uc?export=view&id=drv_photo_1",
        }
        mock_gemini_parts.return_value = (
            {
                "questions": [
                    {
                        "question_no": "1",
                        "question_text": "Label parts of the flower shown below.",
                        "marks": 3,
                        "question_type": "SHORT_ANSWER",
                        "topic_name": "Plant Reproduction",
                        "concept_tag": "flower_parts",
                    }
                ],
                "visuals": [
                    {
                        "page": 1,
                        "type": "diagram",
                        "caption": "Flower cross-section diagram",
                        "question_no": "1",
                        "topic_name": "Plant Reproduction",
                        "bbox_1000": [150, 150, 750, 750],
                    }
                ],
            },
            "ok",
            None,
        )

        img_files = []
        for idx in (1, 2):
            buf = io.BytesIO()
            im = Image.new("RGB", (400, 300), "white")
            # Paint varied pattern inside center box so compressed crop > 900 bytes
            for x in range(80, 300):
                for y in range(50, 220):
                    im.putpixel((x, y), ((x * 7 + y * 3) % 200, (x * 5) % 180, (y * 11) % 210))
            im.save(buf, format="PNG")
            img_files.append(
                SimpleUploadedFile(
                    f"2024_Biology_Page{idx}.png",
                    buf.getvalue(),
                    content_type="image/png",
                )
            )

        self.client.force_authenticate(self.teacher)
        resp = self.client.post(
            "/api/pyq/papers/upload-batch/",
            {
                "board": "CBSE",
                "standard": 10,
                "subject": "Biology",
                "medium": "English",
                "combine_images": "true",
                "files": img_files,
            },
            format="multipart",
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp.data["created_count"], 1)
        paper_data = resp.data["papers"][0]
        self.assertGreaterEqual(paper_data["extraction_metadata"]["visual_count"], 1)
        self.assertGreaterEqual(mock_upload_bytes.call_count, 1)

    @patch("pyq.services.llm_client.get_gemini_config", return_value=("fake_key", "gemini-3.5-flash-lite"))
    @patch("pyq.services.llm_client.requests.post")
    def test_llm_client_cascades_across_models_and_switches_back_after_cooldown(
        self,
        mock_post,
        _mock_cfg,
    ):
        from pyq.services import llm_client

        llm_client.reset_model_cooldowns()
        called_models: list[str] = []
        total_attempts: dict[str, int] = {}

        class _MockResp:
            def __init__(self, status_code: int, payload: dict):
                self.status_code = status_code
                self._payload = payload
                self.text = str(payload)

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise RuntimeError(f"HTTP {self.status_code}")

            def json(self):
                return self._payload

        def _fake_post(url, json=None, timeout=None):
            model = url.split("/models/")[1].split(":")[0]
            called_models.append(model)
            total_attempts[model] = total_attempts.get(model, 0) + 1
            # First wave: 3.5-flash-lite -> 503, 3.1-flash-lite -> 429, 3.5-flash -> 200
            if model == "gemini-3.5-flash-lite" and total_attempts[model] == 1:
                return _MockResp(503, {"error": "overloaded"})
            if model == "gemini-3.1-flash-lite" and total_attempts[model] == 1:
                return _MockResp(429, {"error": "rate limit"})
            return _MockResp(
                200,
                {
                    "candidates": [
                        {
                            "finishReason": "STOP",
                            "content": {"parts": [{"text": '[{"question_no":"1"}]'}]},
                        }
                    ]
                },
            )

        mock_post.side_effect = _fake_post

        # Call 1: 3.5-flash-lite (503) -> 3.1-flash-lite (429) -> 3.5-flash (200 OK)
        parsed1, tag1, _ = llm_client.call_gemini_parts_with_status([{"text": "hi"}])
        self.assertEqual(tag1, "ok")
        self.assertEqual(parsed1, [{"question_no": "1"}])
        self.assertEqual(
            called_models,
            ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"],
        )

        # Call 2 (during <60s cooldown): skips 3.5-flash-lite & 3.1-flash-lite, uses 3.5-flash directly
        called_models.clear()
        parsed2, tag2, _ = llm_client.call_gemini_parts_with_status([{"text": "hi2"}])
        self.assertEqual(tag2, "ok")
        self.assertEqual(called_models, ["gemini-3.5-flash"])

        # Simulate cooldown expiry -> automatically switches back to top model (gemini-3.5-flash-lite)
        called_models.clear()
        llm_client.reset_model_cooldowns()
        parsed3, tag3, _ = llm_client.call_gemini_parts_with_status([{"text": "hi3"}])
        self.assertEqual(tag3, "ok")
        self.assertEqual(called_models, ["gemini-3.5-flash-lite"])

    @patch("pyq.services.llm_client.call_gemini_parts_with_status", return_value=(None, "error", "HTTP 503 on gemini-3.5-flash-lite"))
    @patch("pyq.services.llm_client.call_gemini_json", return_value=None)
    def test_batch_upload_stops_immediately_with_friendly_error_on_ai_outage(
        self,
        _mock_json,
        mock_parts,
    ):
        import pymupdf

        self._enable_pyq_both()

        # Blank page triggers scanned PDF multimodal extraction path
        doc = pymupdf.open()
        doc.new_page(width=400, height=500)
        scanned_bytes = doc.tobytes()
        doc.close()

        good_txt = SimpleUploadedFile(
            "2022_Science.txt",
            b"1. Define Ohm's law clearly. [2 marks]",
            content_type="text/plain",
        )
        scan1 = SimpleUploadedFile("2023_Scan1.pdf", scanned_bytes, content_type="application/pdf")
        scan2 = SimpleUploadedFile("2024_Scan2.pdf", scanned_bytes, content_type="application/pdf")

        # Case 1: First scanned PDF fails with AI outage -> second scanned PDF skipped immediately
        self.client.force_authenticate(self.teacher)
        resp_all_fail = self.client.post(
            "/api/pyq/papers/upload-batch/",
            {
                "board": "CBSE",
                "standard": 10,
                "subject": "Science",
                "medium": "English",
                "files": [scan1, scan2],
            },
            format="multipart",
        )
        self.assertEqual(resp_all_fail.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertTrue(resp_all_fail.data["aborted_early"])
        self.assertEqual(resp_all_fail.data["skipped_remaining"], ["2024_Scan2.pdf"])
        self.assertNotIn("503", resp_all_fail.data["detail"])
        self.assertEqual(mock_parts.call_count, 1)

        # Case 2: First TXT succeeds, second scanned fails -> returns 201 with partial save + early halt notice
        scan1_again = SimpleUploadedFile("2023_Scan1.pdf", scanned_bytes, content_type="application/pdf")
        scan2_again = SimpleUploadedFile("2024_Scan2.pdf", scanned_bytes, content_type="application/pdf")
        resp_partial = self.client.post(
            "/api/pyq/papers/upload-batch/",
            {
                "board": "CBSE",
                "standard": 10,
                "subject": "Science",
                "medium": "English",
                "files": [good_txt, scan1_again, scan2_again],
            },
            format="multipart",
        )
        self.assertEqual(resp_partial.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp_partial.data["created_count"], 1)
        self.assertTrue(resp_partial.data["aborted_early"])
        self.assertEqual(resp_partial.data["skipped_remaining"], ["2024_Scan2.pdf"])
        self.assertEqual(len(resp_partial.data["errors"]), 1)
        self.assertNotIn("503", resp_partial.data["halt_reason"])
