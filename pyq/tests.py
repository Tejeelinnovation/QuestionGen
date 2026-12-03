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
