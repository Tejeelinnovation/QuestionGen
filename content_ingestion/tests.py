"""
Tests for content_ingestion app.
"""

import hashlib
import hmac
import io
import json
import time
import pymupdf as fitz
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from schools.models import School
from .extractors.digital_parser import DigitalPdfExtractor
from .models import (
    DocumentKind,
    ExtractedItem,
    ExtractedPage,
    GranularityDetected,
    IngestionJob,
    ItemType,
    JobStatus,
)
from .services import IngestionService
from .toc_detector import TocDetector

User = get_user_model()


def create_sample_test_pdf() -> bytes:
    """
    Synthesizes a realistic 3-page test PDF in memory with:
    - Page 1: Table of contents (Contents ... 1. Real Numbers .. 2, 2. Polynomials .. 3)
    - Page 2: Two-column layout with Activity, Formula, and Solved Example
    - Page 3: Summary and exercises
    """
    doc = fitz.open()

    # Page 1: TOC
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text(
        fitz.Point(50, 80),
        "TABLE OF CONTENTS\n\n"
        "Chapter 1. Real Numbers .......... 2\n"
        "Chapter 2. Polynomials .......... 3\n",
        fontsize=14,
    )

    # Page 2: Two Column Content
    p2 = doc.new_page(width=595, height=842)
    # Header banner (full width)
    p2.insert_text(fitz.Point(50, 60), "CHAPTER 1: REAL NUMBERS", fontsize=16)

    # Left Column (x=50 to x=250)
    p2.insert_textbox(
        fitz.Rect(50, 100, 270, 300),
        "Activity 1.1\nTake two positive integers a and b. We observe that a = bq + r.\n"
        "This is known as Euclid's Division Lemma.",
        fontsize=11,
    )
    p2.insert_textbox(
        fitz.Rect(50, 320, 270, 500),
        "Formula 1.1:\na = bq + r, 0 <= r < b\nHere q is the quotient and r is the remainder.",
        fontsize=11,
    )

    # Right Column (x=310 to x=540)
    p2.insert_textbox(
        fitz.Rect(310, 100, 540, 300),
        "Example 1.2:\nShow that any positive odd integer is of the form 4q + 1.\n"
        "Solution: Let a be any odd positive integer.",
        fontsize=11,
    )
    p2.insert_textbox(
        fitz.Rect(310, 320, 540, 500),
        "Exercise 1.1:\n1. Use Euclid's algorithm to find the HCF of 135 and 225.\n"
        "2. Show that the square of any positive integer is either of the form 3m or 3m + 1.",
        fontsize=11,
    )

    # Page 3: Chapter 2
    p3 = doc.new_page(width=595, height=842)
    p3.insert_text(fitz.Point(50, 60), "CHAPTER 2: POLYNOMIALS", fontsize=16)
    p3.insert_textbox(
        fitz.Rect(50, 100, 540, 300),
        "Summary:\nA polynomial p(x) of degree n has at most n real zeroes.\n"
        "If alpha and beta are the zeroes of quadratic polynomial ax^2 + bx + c, then sum is -b/a.",
        fontsize=11,
    )

    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


class TocDetectorTests(TestCase):
    def test_detects_table_of_contents_and_granularity(self):
        pdf_bytes = create_sample_test_pdf()
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")

        detector = TocDetector()
        granularity, toc_list = detector.analyze_document(doc)

        self.assertIn(granularity, ["WHOLE_BOOK", "CHAPTER"])
        self.assertTrue(len(toc_list) >= 1)
        doc.close()


class DigitalParserTests(TestCase):
    def test_multi_column_and_block_classification(self):
        pdf_bytes = create_sample_test_pdf()
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")

        extractor = DigitalPdfExtractor()
        page2_data = extractor.extract_page(doc, page_number=2)

        self.assertIn(page2_data["layout_type"], ["TWO_COLUMN", "HYBRID_COLUMN"])
        sections = page2_data["sections"]
        self.assertTrue(len(sections) >= 3)

        section_types = [s["type"] for s in sections]
        self.assertIn("ACTIVITY", section_types)
        self.assertIn("SOLVED_EXAMPLE", section_types)
        self.assertIn("EXERCISE_QUESTION", section_types)

        doc.close()


class IngestionServiceTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="Greenwood High")
        self.user = User.objects.create_user(username="teacher_ingest", password="password123", school=self.school)

    def test_service_lifecycle_chunk_by_chunk(self):
        pdf_bytes = create_sample_test_pdf()
        sample_file = SimpleUploadedFile("math_class10.pdf", pdf_bytes, content_type="application/pdf")

        job = IngestionJob.objects.create(
            uploaded_by=self.user,
            school=self.school,
            title="Class 10 Math Ingestion",
            subject="Mathematics",
            standard=10,
            board="NCERT",
            document_kind=DocumentKind.TEXTBOOK,
            source_file=sample_file,
        )

        service = IngestionService()
        service.initialize_job(job)
        job.refresh_from_db()

        self.assertEqual(job.total_pages, 3)
        self.assertEqual(job.processed_pages, 0)
        self.assertEqual(job.status, JobStatus.PENDING)

        # Process first chunk of 2 pages
        chunk1 = service.process_chunk(job, chunk_size=2)
        job.refresh_from_db()
        self.assertEqual(job.processed_pages, 2)
        self.assertFalse(chunk1["is_finished"])

        # Process final chunk
        chunk2 = service.process_chunk(job, chunk_size=2)
        job.refresh_from_db()
        self.assertEqual(job.processed_pages, 3)
        self.assertEqual(job.status, JobStatus.COMPLETED)
        self.assertTrue(chunk2["is_finished"])

        # Verify pages & items exist
        self.assertEqual(job.pages.count(), 3)
        self.assertTrue(job.items.count() > 0)


class IngestionApiTests(TestCase):
    def setUp(self):
        from users.models import Capability, CapabilityName, UserCapability

        self.school = School.objects.create(name="Greenwood High")

        # 1. Contributor (Teacher with UPLOAD_STUDY_MATERIAL capability)
        self.contributor = User.objects.create_user(username="contributor_teacher", password="password123", school=self.school)
        upload_cap, _ = Capability.objects.get_or_create(name=CapabilityName.UPLOAD_STUDY_MATERIAL)
        UserCapability.objects.create(user=self.contributor, capability=upload_cap)

        # 2. Unauthorized User (Student without capability)
        self.unauthorized_user = User.objects.create_user(username="unauth_student", password="password123", school=self.school)

        # 3. Super Admin
        self.superadmin = User.objects.create_user(username="super_admin_user", password="password123", school=None)
        super_cap, _ = Capability.objects.get_or_create(name=CapabilityName.CREATE_SCHOOL)
        UserCapability.objects.create(user=self.superadmin, capability=super_cap)

        self.client = APIClient()

    def test_permission_and_privacy_separation(self):
        pdf_bytes = create_sample_test_pdf()

        # A. Unauthorized user is blocked from uploading
        self.client.force_authenticate(user=self.unauthorized_user)
        uploaded_file = SimpleUploadedFile("test_book.pdf", pdf_bytes, content_type="application/pdf")
        res_unauth = self.client.post("/api/ingest/jobs/", {"title": "Test", "source_file": uploaded_file}, format="multipart")
        self.assertEqual(res_unauth.status_code, status.HTTP_403_FORBIDDEN)

        # B. Authorized contributor can upload
        self.client.force_authenticate(user=self.contributor)
        uploaded_file2 = SimpleUploadedFile("test_book.pdf", pdf_bytes, content_type="application/pdf")
        res_upload = self.client.post(
            "/api/ingest/jobs/",
            {
                "title": "Contributor Book",
                "subject": "Mathematics",
                "standard": 10,
                "board": "NCERT",
                "document_kind": "TEXTBOOK",
                "source_file": uploaded_file2,
            },
            format="multipart",
        )
        self.assertEqual(res_upload.status_code, status.HTTP_201_CREATED)
        job_id = res_upload.data["id"]

        # C. Contributor CANNOT export JSON or inspect internal training dataset
        res_export_forbidden = self.client.get(f"/api/ingest/jobs/{job_id}/export-json/")
        self.assertEqual(res_export_forbidden.status_code, status.HTTP_403_FORBIDDEN)

        res_chunk_forbidden = self.client.post(f"/api/ingest/jobs/{job_id}/process-chunk/", {"chunk_size": 5}, format="json")
        self.assertEqual(res_chunk_forbidden.status_code, status.HTTP_403_FORBIDDEN)

        # D. Super Admin CAN process chunks and export JSON
        self.client.force_authenticate(user=self.superadmin)
        res_chunk = self.client.post(f"/api/ingest/jobs/{job_id}/process-chunk/", {"chunk_size": 5}, format="json")
        self.assertEqual(res_chunk.status_code, status.HTTP_200_OK)

        res_export = self.client.get(f"/api/ingest/jobs/{job_id}/export-json/")
        self.assertEqual(res_export.status_code, status.HTTP_200_OK)
        self.assertIn("content_tree", res_export.data)
        self.assertEqual(len(res_export.data["content_tree"]), 3)


class TaskQueueTests(TestCase):
    def setUp(self):
        from users.models import Capability, CapabilityName, UserCapability
        self.school = School.objects.create(name="Greenwood High")
        self.superadmin = User.objects.create_user(username="super_admin_queue", password="password123")
        super_cap, _ = Capability.objects.get_or_create(name=CapabilityName.CREATE_SCHOOL)
        UserCapability.objects.create(user=self.superadmin, capability=super_cap)
        self.client = APIClient()
        self.client.force_authenticate(user=self.superadmin)

    def test_queue_position_and_enqueue_endpoints(self):
        from content_ingestion.queue import get_job_queue_position

        job1 = IngestionJob.objects.create(
            title="Book 1",
            school=self.school,
            uploaded_by=self.superadmin,
            status=JobStatus.PENDING,
            total_pages=5,
        )
        job2 = IngestionJob.objects.create(
            title="Book 2",
            school=self.school,
            uploaded_by=self.superadmin,
            status=JobStatus.PENDING,
            total_pages=10,
        )

        # Job 1 is first in queue, Job 2 is second
        self.assertEqual(get_job_queue_position(job1), 1)
        self.assertEqual(get_job_queue_position(job2), 2)

        # When Job 1 transitions to EXTRACTING, its position becomes 0 (active)
        job1.status = JobStatus.EXTRACTING
        job1.save()
        self.assertEqual(get_job_queue_position(job1), 0)
        # Job 2 is now next in line (position 2 because 1 job is extracting)
        self.assertEqual(get_job_queue_position(job2), 2)

        # Test enqueue endpoint
        res_enqueue = self.client.post(f"/api/ingest/jobs/{job2.pk}/enqueue/")
        self.assertEqual(res_enqueue.status_code, status.HTTP_200_OK)
        self.assertIn("queue_position", res_enqueue.data)

        # Test bulk enqueue-all endpoint
        res_bulk = self.client.post("/api/ingest/jobs/enqueue-all/")
        self.assertEqual(res_bulk.status_code, status.HTTP_200_OK)
        self.assertIn("enqueued_count", res_bulk.data)


class WebhookSecurityAndIdempotencyTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="Greenwood High")
        self.user = User.objects.create_user(username="webhook_test_user", password="password123", school=self.school)
        self.job = IngestionJob.objects.create(
            title="Webhook Test Document",
            school=self.school,
            uploaded_by=self.user,
            status=JobStatus.PENDING,
            total_pages=2,
        )
        self.secret = "test_webhook_secret_key_12345"
        self.client = APIClient()

    def _sign(self, body_bytes: bytes, timestamp: int, secret: str = None) -> str:
        s = secret or self.secret
        to_sign = f"{timestamp}.".encode("utf-8") + body_bytes
        return hmac.new(s.encode("utf-8"), to_sign, hashlib.sha256).hexdigest()

    def _make_sample_payload(self, num_pages: int = 2, idempotency_key: str = "idemp_test_1") -> dict:
        pages = []
        for p in range(1, num_pages + 1):
            pages.append({
                "page_number": p,
                "layout_type": "SINGLE_COLUMN",
                "raw_text": f"Sample page {p} content",
                "chapter_number": 1,
                "sections": [
                    {
                        "type": "PARAGRAPH",
                        "heading": f"Section {p}.1",
                        "text": f"Paragraph content for page {p}",
                        "column_index": 0,
                    }
                ],
            })
        return {
            "job_id": self.job.pk,
            "idempotency_key": idempotency_key,
            "status": "COMPLETED",
            "granularity": "SINGLE_CHAPTER",
            "chapters": [
                {
                    "chapter_number": 1,
                    "title": "Chapter 1: Intro",
                    "start_page": 1,
                    "end_page": num_pages,
                }
            ],
            "pages": pages,
            "total_pages": num_pages,
            "engine": "Docling AI (DocLayNet)",
        }

    @override_settings(INGESTION_WEBHOOK_SECRET="test_webhook_secret_key_12345", DEBUG=False)
    def test_webhook_rejects_missing_signature(self):
        payload = self._make_sample_payload()
        raw = json.dumps(payload).encode("utf-8")
        now_ts = int(time.time())
        res = self.client.post(
            f"/api/ingest/jobs/{self.job.pk}/webhook/",
            data=raw,
            content_type="application/json",
            HTTP_X_INGESTION_TIMESTAMP=str(now_ts),
        )
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertIn("Missing X-Ingestion-Signature", res.data["detail"])

    @override_settings(INGESTION_WEBHOOK_SECRET="test_webhook_secret_key_12345", DEBUG=False)
    def test_webhook_rejects_missing_timestamp(self):
        payload = self._make_sample_payload()
        raw = json.dumps(payload).encode("utf-8")
        now_ts = int(time.time())
        sig = self._sign(raw, now_ts)
        res = self.client.post(
            f"/api/ingest/jobs/{self.job.pk}/webhook/",
            data=raw,
            content_type="application/json",
            HTTP_X_INGESTION_SIGNATURE=f"sha256={sig}",
            # Omit HTTP_X_INGESTION_TIMESTAMP
        )
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertIn("Missing X-Ingestion-Timestamp", res.data["detail"])

    @override_settings(INGESTION_WEBHOOK_SECRET="test_webhook_secret_key_12345", DEBUG=False)
    def test_webhook_rejects_expired_timestamp_older_than_10_minutes(self):
        payload = self._make_sample_payload()
        raw = json.dumps(payload).encode("utf-8")
        # 11 minutes ago = 660 seconds old
        expired_ts = int(time.time()) - 660
        sig = self._sign(raw, expired_ts)
        res = self.client.post(
            f"/api/ingest/jobs/{self.job.pk}/webhook/",
            data=raw,
            content_type="application/json",
            HTTP_X_INGESTION_SIGNATURE=f"sha256={sig}",
            HTTP_X_INGESTION_TIMESTAMP=str(expired_ts),
        )
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertIn("expired", res.data["detail"])

    @override_settings(INGESTION_WEBHOOK_SECRET="test_webhook_secret_key_12345", DEBUG=False)
    def test_webhook_rejects_raw_secret_header_without_hmac(self):
        payload = self._make_sample_payload()
        raw = json.dumps(payload).encode("utf-8")
        # Attacker tries sending the raw secret in header without computing HMAC signature
        res = self.client.post(
            f"/api/ingest/jobs/{self.job.pk}/webhook/",
            data=raw,
            content_type="application/json",
            HTTP_X_INGESTION_SECRET=self.secret,
        )
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertIn("Missing X-Ingestion-Signature", res.data["detail"])

    @override_settings(INGESTION_WEBHOOK_SECRET="test_webhook_secret_key_12345", DEBUG=False)
    def test_webhook_rejects_invalid_or_tampered_signature(self):
        payload = self._make_sample_payload()
        raw = json.dumps(payload).encode("utf-8")
        now_ts = int(time.time())
        bad_sig = "sha256=" + "0" * 64
        res = self.client.post(
            f"/api/ingest/jobs/{self.job.pk}/webhook/",
            data=raw,
            content_type="application/json",
            HTTP_X_INGESTION_SIGNATURE=bad_sig,
            HTTP_X_INGESTION_TIMESTAMP=str(now_ts),
        )
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertIn("Invalid HMAC signature", res.data["detail"])

    @override_settings(INGESTION_WEBHOOK_SECRET="test_webhook_secret_key_12345", DEBUG=False)
    def test_webhook_accepts_valid_signature_and_populates_data(self):
        payload = self._make_sample_payload(num_pages=2, idempotency_key="run_001")
        raw = json.dumps(payload).encode("utf-8")
        now_ts = int(time.time())
        sig = self._sign(raw, now_ts)
        res = self.client.post(
            f"/api/ingest/jobs/{self.job.pk}/webhook/",
            data=raw,
            content_type="application/json",
            HTTP_X_INGESTION_SIGNATURE=f"sha256={sig}",
            HTTP_X_INGESTION_TIMESTAMP=str(now_ts),
            HTTP_X_IDEMPOTENCY_KEY="run_001",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["status"], "SUCCESS")
        self.assertFalse(res.data["idempotent_replay"])

        self.job.refresh_from_db()
        self.assertEqual(self.job.status, JobStatus.COMPLETED)
        self.assertEqual(self.job.chapters.count(), 1)
        self.assertEqual(self.job.pages.count(), 2)
        self.assertEqual(self.job.items.count(), 2)
        self.assertEqual(self.job.metadata.get("idempotency_key"), "run_001")

    @override_settings(INGESTION_WEBHOOK_SECRET="test_webhook_secret_key_12345", DEBUG=False)
    def test_webhook_idempotency_key_avoids_reprocessing(self):
        payload = self._make_sample_payload(num_pages=2, idempotency_key="idemp_identical_01")
        raw = json.dumps(payload).encode("utf-8")
        now_ts = int(time.time())
        sig = self._sign(raw, now_ts)

        # First request: should process
        res1 = self.client.post(
            f"/api/ingest/jobs/{self.job.pk}/webhook/",
            data=raw,
            content_type="application/json",
            HTTP_X_INGESTION_SIGNATURE=f"sha256={sig}",
            HTTP_X_INGESTION_TIMESTAMP=str(now_ts),
            HTTP_X_IDEMPOTENCY_KEY="idemp_identical_01",
        )
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        self.assertFalse(res1.data["idempotent_replay"])

        self.job.refresh_from_db()
        self.assertEqual(self.job.pages.count(), 2)
        self.assertEqual(self.job.items.count(), 2)

        # Duplicate request with same key: should be detected as idempotent replay
        res2 = self.client.post(
            f"/api/ingest/jobs/{self.job.pk}/webhook/",
            data=raw,
            content_type="application/json",
            HTTP_X_INGESTION_SIGNATURE=f"sha256={sig}",
            HTTP_X_INGESTION_TIMESTAMP=str(now_ts),
            HTTP_X_IDEMPOTENCY_KEY="idemp_identical_01",
        )
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertTrue(res2.data["idempotent_replay"])

        # Database rows should be completely untouched
        self.job.refresh_from_db()
        self.assertEqual(self.job.pages.count(), 2)
        self.assertEqual(self.job.items.count(), 2)

    @override_settings(INGESTION_WEBHOOK_SECRET="test_webhook_secret_key_12345", DEBUG=False)
    def test_webhook_safe_retry_with_new_key_replaces_cleanly(self):
        # 1. Initial extraction with 2 pages
        payload1 = self._make_sample_payload(num_pages=2, idempotency_key="run_initial")
        raw1 = json.dumps(payload1).encode("utf-8")
        now_ts1 = int(time.time())
        sig1 = self._sign(raw1, now_ts1)
        self.client.post(
            f"/api/ingest/jobs/{self.job.pk}/webhook/",
            data=raw1,
            content_type="application/json",
            HTTP_X_INGESTION_SIGNATURE=f"sha256={sig1}",
            HTTP_X_INGESTION_TIMESTAMP=str(now_ts1),
            HTTP_X_IDEMPOTENCY_KEY="run_initial",
        )
        self.job.refresh_from_db()
        self.assertEqual(self.job.pages.count(), 2)

        # 2. Retry with a new key and 3 pages (e.g. cloud runner re-ran and extracted more pages)
        payload2 = self._make_sample_payload(num_pages=3, idempotency_key="run_retry_updated")
        raw2 = json.dumps(payload2).encode("utf-8")
        now_ts2 = int(time.time())
        sig2 = self._sign(raw2, now_ts2)
        res2 = self.client.post(
            f"/api/ingest/jobs/{self.job.pk}/webhook/",
            data=raw2,
            content_type="application/json",
            HTTP_X_INGESTION_SIGNATURE=f"sha256={sig2}",
            HTTP_X_INGESTION_TIMESTAMP=str(now_ts2),
            HTTP_X_IDEMPOTENCY_KEY="run_retry_updated",
        )
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertFalse(res2.data["idempotent_replay"])

        # Replaced cleanly: now 3 pages and 3 items without orphans
        self.job.refresh_from_db()
        self.assertEqual(self.job.pages.count(), 3)
        self.assertEqual(self.job.items.count(), 3)
        self.assertEqual(self.job.metadata.get("idempotency_key"), "run_retry_updated")

    @override_settings(INGESTION_WEBHOOK_SECRET="test_webhook_secret_key_12345", DEBUG=False)
    def test_webhook_progress_heartbeat_signed(self):
        progress_payload = {
            "job_id": self.job.pk,
            "status": "PROGRESS",
            "processed_pages": 1,
            "total_pages": 4,
            "current_stage": "Extracting page 1...",
        }
        raw = json.dumps(progress_payload).encode("utf-8")
        now_ts = int(time.time())
        sig = self._sign(raw, now_ts)
        res = self.client.post(
            f"/api/ingest/jobs/{self.job.pk}/webhook/",
            data=raw,
            content_type="application/json",
            HTTP_X_INGESTION_SIGNATURE=f"sha256={sig}",
            HTTP_X_INGESTION_TIMESTAMP=str(now_ts),
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["status"], "PROGRESS_UPDATED")
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, JobStatus.EXTRACTING)
        self.assertEqual(self.job.processed_pages, 1)
        self.assertEqual(self.job.total_pages, 4)

    @override_settings(INGESTION_WEBHOOK_SECRET="test_webhook_secret_key_12345", DEBUG=False)
    def test_webhook_failed_status_signed(self):
        failed_payload = {
            "job_id": self.job.pk,
            "status": "FAILED",
            "error_message": "Worker ran out of disk space.",
        }
        raw = json.dumps(failed_payload).encode("utf-8")
        now_ts = int(time.time())
        sig = self._sign(raw, now_ts)
        res = self.client.post(
            f"/api/ingest/jobs/{self.job.pk}/webhook/",
            data=raw,
            content_type="application/json",
            HTTP_X_INGESTION_SIGNATURE=f"sha256={sig}",
            HTTP_X_INGESTION_TIMESTAMP=str(now_ts),
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["status"], "ERROR_RECORDED")
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, JobStatus.FAILED)
        self.assertIn("out of disk space", self.job.error_message)


class Phase1DocumentIngestionTests(TestCase):
    """
    Tests for Phase 1 additions:
    - Nullable board/standard/subject/document_kind
    - Removal of placeholder TOC generators (Main Chapter / Extracted Document)
    - Teacher-provided metadata overrides inference
    - Low-confidence probe-error fallback to UNKNOWN (never TEXTBOOK)
    - Newspaper multi-modal classification and non-educational tolerance
    """

    def setUp(self):
        self.school = School.objects.create(name="Delhi Public School")
        self.user = User.objects.create_user(
            username="teacher_phase1", password="password123", school=self.school, is_superuser=True
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.secret = "test_phase1_secret_98765"

    def _sign(self, raw_bytes: bytes, timestamp: int) -> str:
        to_sign = f"{timestamp}.".encode("utf-8") + raw_bytes
        return hmac.new(self.secret.encode("utf-8"), to_sign, hashlib.sha256).hexdigest()

    def test_nullable_fields_default_to_none_when_omitted(self):
        job = IngestionJob.objects.create(title="Unspecified Document", school=self.school)
        self.assertIsNone(job.board)
        self.assertIsNone(job.standard)
        self.assertIsNone(job.subject)
        self.assertIsNone(job.document_kind)
        self.assertIsNone(job.classification_confidence)
        self.assertEqual(job.classification_evidence, "")

    def test_no_toc_found_returns_empty_and_unknown_granularity(self):
        """Multi-page document without TOC must NOT fabricate a 'Main Chapter' entry."""
        doc = fitz.open()
        for i in range(16):
            p = doc.new_page(width=595, height=842)
            p.insert_text(fitz.Point(50, 100), f"Generic report content on page {i+1} without chapter markers.")

        detector = TocDetector()
        granularity, toc_list = detector.analyze_document(doc)
        doc.close()

        self.assertEqual(granularity, GranularityDetected.UNKNOWN)
        self.assertEqual(toc_list, [])

    def test_teacher_metadata_override_in_classifier(self):
        from .document_classifier import classify_document

        # Even on an empty/arbitrary file, teacher's explicit document_kind overrides inference
        res = classify_document("nonexistent_path.pdf", user_document_kind="WORKSHEET_OR_EXAM")
        self.assertEqual(res.kind, "WORKSHEET_OR_EXAM")
        self.assertEqual(res.confidence, 1.0)
        self.assertIn("Teacher specified", res.evidence)

    def test_probe_error_fallback_returns_unknown_low_confidence(self):
        from .document_classifier import classify_document

        # On error/missing file without user override, returns UNKNOWN with low confidence, NOT TEXTBOOK
        res = classify_document("completely_missing_file_404.pdf")
        self.assertEqual(res.kind, "UNKNOWN")
        self.assertLessEqual(res.confidence, 0.20)
        self.assertNotIn("TEXTBOOK", res.kind)

    @override_settings(INGESTION_WEBHOOK_SECRET="test_phase1_secret_98765", DEBUG=False)
    def test_webhook_preserves_teacher_metadata_override(self):
        # Teacher specified NOTES on upload
        job = IngestionJob.objects.create(
            title="Class Notes",
            document_kind=DocumentKind.NOTES,
            school=self.school,
        )
        now_ts = int(time.time())
        # Microservice payload sends inferred document_kind=TEXTBOOK
        payload = {
            "job_id": job.pk,
            "status": "COMPLETED",
            "document_kind": "TEXTBOOK",
            "classification_confidence": 0.85,
            "classification_evidence": "Inferred from printed layout",
            "table_of_contents": [],
            "pages": [],
        }
        raw = json.dumps(payload).encode("utf-8")
        sig = self._sign(raw, now_ts)
        res = self.client.post(
            f"/api/ingest/jobs/{job.pk}/webhook/",
            data=raw,
            content_type="application/json",
            HTTP_X_INGESTION_SIGNATURE=f"sha256={sig}",
            HTTP_X_INGESTION_TIMESTAMP=str(now_ts),
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        job.refresh_from_db()
        # Teacher choice preserved!
        self.assertEqual(job.document_kind, DocumentKind.NOTES)
        self.assertIn(job.table_of_contents, (None, []))
        self.assertEqual(job.chapters.count(), 0)

    @override_settings(INGESTION_WEBHOOK_SECRET="test_phase1_secret_98765", DEBUG=False)
    def test_webhook_non_educational_document_warning_does_not_block(self):
        job = IngestionJob.objects.create(title="Daily Paper", school=self.school)
        now_ts = int(time.time())
        payload = {
            "job_id": job.pk,
            "status": "COMPLETED",
            "document_kind": "NEWSPAPER",
            "classification_confidence": 0.98,
            "classification_evidence": "Masthead match; Broadsheet dimensions",
            "table_of_contents": [],
            "pages": [],
        }
        raw = json.dumps(payload).encode("utf-8")
        sig = self._sign(raw, now_ts)
        res = self.client.post(
            f"/api/ingest/jobs/{job.pk}/webhook/",
            data=raw,
            content_type="application/json",
            HTTP_X_INGESTION_SIGNATURE=f"sha256={sig}",
            HTTP_X_INGESTION_TIMESTAMP=str(now_ts),
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        job.refresh_from_db()
        self.assertEqual(job.status, JobStatus.COMPLETED)
        self.assertEqual(job.document_kind, "NEWSPAPER")
        self.assertEqual(job.classification_confidence, 0.98)
        self.assertIn("Masthead match", job.classification_evidence)
        self.assertFalse(job.is_educational)

    def test_newspaper_classification_on_real_pdf_if_available(self):
        import os
        from .document_classifier import classify_document

        toi_path = r"D:\PDFS_For the Testing\NewsPaper\Times of India_TOIDelhiBS-Delhi_20261001.pdf"
        if os.path.exists(toi_path):
            res = classify_document(toi_path)
            self.assertEqual(res.kind, "NEWSPAPER")
            self.assertGreaterEqual(res.confidence, 0.90)
            self.assertIn("times of india", res.evidence.lower())
            self.assertIn("broadsheet", res.evidence.lower())

            doc = fitz.open(toi_path)
            detector = TocDetector()
            granularity, toc_list = detector.analyze_document(doc)
            doc.close()
            # Must NOT fabricate TOC
            self.assertEqual(toc_list, [])


class NullMetadataAndFilteringTests(APITestCase):
    """
    Tests ensuring null board/standard/subject/document_kind:
    1. Does not break creation or serializer coercion (accepts null, 'null', '', 'AUTO')
    2. Does not break list, detail, or search/filter views
    3. Does not break question generation and content filtering
    """

    def setUp(self):
        from users.models import Capability, CapabilityName, UserCapability

        self.school = School.objects.create(name="Delhi Public School")
        self.user = User.objects.create_user(
            username="teacher_null_meta",
            email="teacher@dps.edu",
            password="secretpassword",
            school=self.school,
        )
        upload_cap, _ = Capability.objects.get_or_create(name=CapabilityName.UPLOAD_STUDY_MATERIAL)
        UserCapability.objects.create(user=self.user, capability=upload_cap)

        self.admin = User.objects.create_user(
            username="admin_null_meta",
            email="admin@dps.edu",
            password="adminpassword",
            school=None,
        )
        super_cap, _ = Capability.objects.get_or_create(name=CapabilityName.CREATE_SCHOOL)
        UserCapability.objects.create(user=self.admin, capability=super_cap)

        self.client = APIClient()
        self.client.force_authenticate(user=self.admin)

    def test_create_job_with_explicit_null_json(self):
        from .serializers import IngestionJobCreateSerializer

        dummy_file = SimpleUploadedFile("sample.pdf", b"%PDF-1.4 dummy", content_type="application/pdf")
        data = {
            "title": "Unspecified Material",
            "standard": None,
            "board": None,
            "subject": None,
            "document_kind": None,
            "source_file": dummy_file,
        }
        serializer = IngestionJobCreateSerializer(data=data)
        self.assertTrue(serializer.is_valid(), serializer.errors)
        job = serializer.save(uploaded_by=self.user, school=self.school)
        self.assertIsNone(job.standard)
        self.assertIsNone(job.board)
        self.assertIsNone(job.subject)
        self.assertIsNone(job.document_kind)

    def test_create_job_with_string_null_and_empty_and_auto(self):
        """
        Simulate multipart/form-data where nulls might arrive as 'null', '', or 'AUTO'.
        """
        from .serializers import IngestionJobCreateSerializer

        dummy_file = SimpleUploadedFile("sample2.pdf", b"%PDF-1.4 dummy", content_type="application/pdf")
        data = {
            "title": "FormData Material",
            "standard": "null",
            "board": "",
            "subject": "None",
            "document_kind": "AUTO",
            "source_file": dummy_file,
        }
        serializer = IngestionJobCreateSerializer(data=data)
        self.assertTrue(serializer.is_valid(), serializer.errors)
        job = serializer.save(uploaded_by=self.user, school=self.school)
        self.assertIsNone(job.standard)
        self.assertIsNone(job.board)
        self.assertIsNone(job.subject)
        self.assertIsNone(job.document_kind)

    def test_list_and_detail_views_serialize_null_metadata_safely(self):
        job = IngestionJob.objects.create(
            title="Null Meta Book",
            board=None,
            standard=None,
            subject=None,
            document_kind=None,
            uploaded_by=self.user,
            school=self.school,
        )
        res = self.client.get("/api/ingest/jobs/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        found = [j for j in res.data if j["id"] == job.id][0]
        self.assertIsNone(found["standard"])
        self.assertIsNone(found["board"])
        self.assertIsNone(found["subject"])
        self.assertIsNone(found["document_kind"])

        detail_res = self.client.get(f"/api/ingest/jobs/{job.id}/")
        self.assertEqual(detail_res.status_code, status.HTTP_200_OK)
        self.assertIsNone(detail_res.data["standard"])
        self.assertIsNone(detail_res.data["board"])

    def test_filter_jobs_by_null_and_exact_values(self):
        job_null = IngestionJob.objects.create(
            title="Null Job",
            board=None,
            standard=None,
            uploaded_by=self.user,
            school=self.school,
        )
        job_cbse_10 = IngestionJob.objects.create(
            title="Class 10 CBSE Math",
            board="CBSE",
            standard=10,
            uploaded_by=self.user,
            school=self.school,
        )

        # Filter by null standard
        res_null_std = self.client.get("/api/ingest/jobs/?standard=null")
        self.assertEqual(res_null_std.status_code, status.HTTP_200_OK)
        ids = [j["id"] for j in res_null_std.data]
        self.assertIn(job_null.id, ids)
        self.assertNotIn(job_cbse_10.id, ids)

        # Filter by standard 10
        res_std_10 = self.client.get("/api/ingest/jobs/?standard=10")
        self.assertEqual(res_std_10.status_code, status.HTTP_200_OK)
        ids = [j["id"] for j in res_std_10.data]
        self.assertIn(job_cbse_10.id, ids)
        self.assertNotIn(job_null.id, ids)

        # Filter by null board
        res_null_board = self.client.get("/api/ingest/jobs/?board=null")
        self.assertEqual(res_null_board.status_code, status.HTTP_200_OK)
        ids = [j["id"] for j in res_null_board.data]
        self.assertIn(job_null.id, ids)
        self.assertNotIn(job_cbse_10.id, ids)

    def test_question_generation_and_filtering_with_null_metadata(self):
        """
        Verify that question filtering and seeded bank generation do not crash
        when board, standard, subject, or constraints contain null/None.
        """
        from content.filters import filter_questions
        from content.models import Book, Chapter, Topic, Question
        from generation.services.seeded_bank import SeededBankGenerationService

        book = Book.objects.create(
            title="General Reference",
            subject="General",
            grade="Class 10",
            board="CBSE",
        )
        chapter = Chapter.objects.create(book=book, title="Chapter 1", chapter_order=1)
        topic = Topic.objects.create(chapter=chapter, name="Topic 1")
        q = Question.objects.create(
            topic=topic,
            question_text="What is a test question?",
            question_type="SHORT_ANSWER",
            difficulty="MEDIUM",
            learner_level="INTERMEDIATE",
            marks=2.0,
            is_active=True,
        )

        # Filter questions with null / None / empty params
        qs = Question.objects.filter(id=q.id)
        filtered = filter_questions(qs, {
            "board": None,
            "topic_id": None,
            "difficulty": None,
            "search": None,
            "marks": None,
        })
        self.assertEqual(filtered.count(), 1)

        # Question generation service with null values in constraints
        service = SeededBankGenerationService()
        drafts = service.generate_questions(
            chapter=chapter.id,
            constraints={
                "difficulty": None,
                "question_type": None,
                "learner_level": None,
                "marks": None,
                "school": None,
                "validation_workflow_enabled": None,
            },
        )
        self.assertGreaterEqual(len(drafts), 1)
        self.assertEqual(drafts[0].question_text, "What is a test question?")


class GeminiCacheAndBatchReliabilityTests(APITestCase):
    """
    Tests for Phase 8 Neon Database Gemini result caching and
    Phase 9 batch page checkpointing and resumption.
    """

    def setUp(self):
        self.client = APIClient()
        self.school = School.objects.create(name="Cache Test School")
        self.user = User.objects.create_user(
            username="cacheteacher",
            email="cacheteacher@school.org",
            password="testpassword",
            school=self.school,
            role="CONTRIBUTOR",
        )
        self.job = IngestionJob.objects.create(
            uploaded_by=self.user,
            school=self.school,
            title="Batch Reliability Book",
            status=JobStatus.PENDING,
            total_pages=20,
            processed_pages=0,
        )

    def test_gemini_cache_endpoint(self):
        """Tests GET and POST /api/ingest/cache/gemini/."""
        cache_key = "test_neon_cache_key_999"

        # Initially 404
        get_res = self.client.get(f"/api/ingest/cache/gemini/?key={cache_key}")
        self.assertEqual(get_res.status_code, status.HTTP_404_NOT_FOUND)

        # Store cache entry
        post_data = {
            "cache_key": cache_key,
            "file_hash": "hash_123",
            "page_number": 5,
            "prompt_version": "v1",
            "response_data": {"extracted_notes": "Sample physics notes"},
        }
        post_res = self.client.post("/api/ingest/cache/gemini/", data=post_data, format="json")
        self.assertEqual(post_res.status_code, status.HTTP_200_OK)
        self.assertEqual(post_res.data.get("status"), "CACHED")

        # Now GET returns cached entry
        get_res2 = self.client.get(f"/api/ingest/cache/gemini/?key={cache_key}")
        self.assertEqual(get_res2.status_code, status.HTTP_200_OK)
        self.assertTrue(get_res2.data.get("found"))
        self.assertEqual(get_res2.data.get("response_data"), {"extracted_notes": "Sample physics notes"})

    @override_settings(INGESTION_WEBHOOK_SECRET="test_batch_secret_123", DEBUG=False)
    def test_batch_pages_checkpointing_and_resumption(self):
        """Tests sending intermediate BATCH_PAGES and retrieving GET_RESUME_STATE."""
        secret = "test_batch_secret_123"

        def _make_signed_post(url, payload):
            raw_bytes = json.dumps(payload).encode("utf-8")
            ts = int(time.time())
            sig = hmac.new(secret.encode("utf-8"), f"{ts}.".encode("utf-8") + raw_bytes, hashlib.sha256).hexdigest()
            return self.client.post(
                url,
                data=raw_bytes,
                content_type="application/json",
                HTTP_X_INGESTION_TIMESTAMP=str(ts),
                HTTP_X_INGESTION_SIGNATURE=f"sha256={sig}",
            )

        # 1. Send batch for pages 1 to 3
        batch_payload = {
            "status": "BATCH_PAGES",
            "total_pages": 20,
            "pages": [
                {"page_number": 1, "raw_text": "Page 1 intro", "sections": [{"type": "PARAGRAPH", "text": "Intro text"}]},
                {"page_number": 2, "raw_text": "Page 2 content", "sections": [{"type": "DEFINITION", "text": "Newton law"}]},
                {"page_number": 3, "raw_text": "Page 3 exercises", "sections": [{"type": "EXERCISE_QUESTION", "text": "Solve for x"}]},
            ],
        }
        res = _make_signed_post(f"/api/ingest/jobs/{self.job.pk}/webhook/", batch_payload)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data.get("status"), "BATCH_SAVED")
        self.assertEqual(res.data.get("stored_pages"), [1, 2, 3])

        # Verify pages exist in database
        self.job.refresh_from_db()
        self.assertEqual(self.job.pages.count(), 3)
        self.assertEqual(self.job.processed_pages, 3)

        # 2. Check resume state
        resume_res = _make_signed_post(f"/api/ingest/jobs/{self.job.pk}/webhook/", {"status": "GET_RESUME_STATE"})
        self.assertEqual(resume_res.status_code, status.HTTP_200_OK)
        self.assertEqual(resume_res.data.get("stored_pages"), [1, 2, 3])
        self.assertEqual(resume_res.data.get("processed_pages"), 3)

    @override_settings(INGESTION_WEBHOOK_SECRET="test_crash_resume_secret_456", DEBUG=False)
    def test_job_killed_halfway_resumes_without_redoing_stored_pages(self):
        """
        Item 8: Demonstrates a job killed halfway (after 5 of 10 pages)
        and resumed by a new worker which fetches stored_pages and only processes pages 6-10.
        """
        secret = "test_crash_resume_secret_456"

        def _make_signed_post(url, payload):
            raw_bytes = json.dumps(payload).encode("utf-8")
            ts = int(time.time())
            sig = hmac.new(secret.encode("utf-8"), f"{ts}.".encode("utf-8") + raw_bytes, hashlib.sha256).hexdigest()
            return self.client.post(
                url,
                data=raw_bytes,
                content_type="application/json",
                HTTP_X_INGESTION_TIMESTAMP=str(ts),
                HTTP_X_INGESTION_SIGNATURE=f"sha256={sig}",
            )

        # Worker 1 starts: processes pages 1 to 5, saves batch, then dies (killed)
        worker1_pages = [{"page_number": p, "raw_text": f"Text on page {p}", "sections": []} for p in range(1, 6)]
        res1 = _make_signed_post(f"/api/ingest/jobs/{self.job.pk}/webhook/", {
            "status": "BATCH_PAGES",
            "total_pages": 10,
            "pages": worker1_pages,
        })
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        self.assertEqual(res1.data.get("stored_pages"), [1, 2, 3, 4, 5])

        # Simulate Worker 1 crashing: database has 5 pages saved, job is EXTRACTING
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, "EXTRACTING")
        self.assertEqual(self.job.processed_pages, 5)
        self.assertEqual(set(self.job.pages.values_list("page_number", flat=True)), {1, 2, 3, 4, 5})

        # Worker 2 spawns: queries GET_RESUME_STATE before doing any work
        resume_res = _make_signed_post(f"/api/ingest/jobs/{self.job.pk}/webhook/", {"status": "GET_RESUME_STATE"})
        self.assertEqual(resume_res.status_code, status.HTTP_200_OK)
        already_stored = set(resume_res.data.get("stored_pages", []))
        self.assertEqual(already_stored, {1, 2, 3, 4, 5})

        # Worker 2 computes remaining pages: only 6 to 10
        total_pages = 10
        remaining_pages = [p for p in range(1, total_pages + 1) if p not in already_stored]
        self.assertEqual(remaining_pages, [6, 7, 8, 9, 10])

        # Worker 2 extracts only remaining pages and streams batch
        worker2_pages = [{"page_number": p, "raw_text": f"Text on page {p}", "sections": []} for p in remaining_pages]
        res2 = _make_signed_post(f"/api/ingest/jobs/{self.job.pk}/webhook/", {
            "status": "BATCH_PAGES",
            "total_pages": 10,
            "pages": worker2_pages,
        })
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertEqual(res2.data.get("stored_pages"), list(range(1, 11)))

        # Worker 2 completes job
        complete_res = _make_signed_post(f"/api/ingest/jobs/{self.job.pk}/webhook/", {
            "status": "COMPLETED",
            "total_pages": 10,
            "processed_pages": 10,
            "document_kind": "SINGLE_CHAPTER",
        })
        self.assertEqual(complete_res.status_code, status.HTTP_200_OK)

        self.job.refresh_from_db()
        self.assertEqual(self.job.status, "COMPLETED")
        self.assertEqual(self.job.processed_pages, 10)
        self.assertEqual(self.job.pages.count(), 10)

    def test_webhook_retry_after_simulated_60s_backend_sleep(self):
        """
        Item 8: Tests worker webhook retry loop surviving Render free-tier cold starts
        (e.g., connection timeouts or 503 sleeping instances for ~60s before waking).
        """
        from unittest.mock import patch, MagicMock
        from document_ai_worker.cli_extractor import send_webhook
        import requests

        attempt_count = 0

        def simulated_render_cold_start(*args, **kwargs):
            nonlocal attempt_count
            attempt_count += 1
            if attempt_count < 4:
                # First 3 attempts fail while Render instance is spinning up (~60s sleep)
                mock_resp = MagicMock()
                mock_resp.status_code = 503
                mock_resp.text = "Service Unavailable - Instance waking up"
                mock_resp.raise_for_status.side_effect = requests.exceptions.HTTPError(response=mock_resp)
                return mock_resp
            # 4th attempt: backend is awake and returns success
            success_resp = MagicMock()
            success_resp.status_code = 200
            success_resp.json.return_value = {"status": "BATCH_SAVED", "stored_pages": [1, 2, 3]}
            success_resp.text = '{"status": "BATCH_SAVED"}'
            return success_resp

        # Patch requests.post and sleep (to avoid delaying unit test suite)
        with patch("requests.post", side_effect=simulated_render_cold_start) as mock_post, \
             patch("time.sleep", return_value=None) as mock_sleep:
            res = send_webhook(
                callback_url="https://questiongen-staging.onrender.com/api/ingest/jobs/99/webhook/",
                secret="secret_abc",
                payload={"status": "BATCH_PAGES", "pages": [{"page_number": 1}]},
                retries=6,
            )
            self.assertTrue(res)
            self.assertEqual(attempt_count, 4)
            self.assertEqual(mock_sleep.call_count, 3)
            # Confirm progressive backoff was called
            delays = [call[0][0] for call in mock_sleep.call_args_list]
            self.assertEqual(delays, [5, 10, 15])


class CanonicalPdfSyncAndVisibilityTests(TestCase):
    """
    Phase 1 tests:
    - Paper Creation PDF inspections sync into CanonicalPdfDocument + PageFingerprint
      and create a COMPLETED IngestionJob (source_origin=PAPER_CREATION) without worker re-extraction.
    - Non-Super-Admin uploaders (even with UPLOAD_STUDY_MATERIAL) NEVER see PAPER_CREATION jobs;
      only Super Admin sees both EXPLICIT_INGESTION and PAPER_CREATION jobs.
    - IngestionQueueWorker never picks up PAPER_CREATION jobs.
    """

    def setUp(self):
        from users.models import Capability, UserCapability
        from schools.models import School

        self.client = APIClient()
        self.school = School.objects.create(name="Test Academy", max_students=100, max_teachers=20)
        self.super_admin = User.objects.create_user(
            username="super_ingest",
            email="super@test.com",
            password="pass",
            role="Super Admin",
            is_superuser=True,
        )
        self.teacher = User.objects.create_user(
            username="teacher_ingest",
            email="teacher@test.com",
            password="pass",
            role="Teacher",
            school=self.school,
        )
        cap_upload, _ = Capability.objects.get_or_create(name="UPLOAD_STUDY_MATERIAL")
        UserCapability.objects.create(user=self.teacher, capability=cap_upload, granted_by=self.super_admin)

    def test_paper_creation_sync_and_strict_visibility(self):
        from content_ingestion.canonical_service import (
            sync_paper_inspection_to_canonical_and_ingestion,
            update_canonical_diagrams_from_paper,
        )
        from content_ingestion.models import (
            CanonicalPdfDocument,
            IngestionSourceOrigin,
            PageFingerprint,
        )
        from content_ingestion.queue import IngestionQueueWorker

        # 1. Teacher has one explicit Data Ingestion job
        explicit_job = IngestionJob.objects.create(
            uploaded_by=self.teacher,
            school=self.school,
            source_origin=IngestionSourceOrigin.EXPLICIT_INGESTION,
            title="Teacher Explicit Notes",
            status=JobStatus.COMPLETED,
            total_pages=2,
            processed_pages=2,
        )

        # 2. Teacher inspects a PDF during Paper Creation -> synced to Canonical + Ingestion
        summary = {
            "inspection_id": "insp_abc123",
            "filename": "physics_ch1.pdf",
            "detected_title": "Laws of Motion",
            "detected_subject": "Physics",
            "page_count": 2,
            "word_count": 120,
            "full_text": "--- [Page 1] ---\nNewton's First Law of Motion.\n\n--- [Page 2] ---\nForce equals mass times acceleration.",
            "detected_figures": [
                {
                    "figure_id": "fig_p2_1",
                    "page_number": 2,
                    "width": 300,
                    "height": 200,
                    "caption": "Free body diagram",
                }
            ],
        }
        page_sigs = [
            {"page_number": 1, "text_hash": "th_1", "page_hash": "ph_1", "raw_text": "Newton's First Law of Motion."},
            {"page_number": 2, "text_hash": "th_2", "page_hash": "ph_2", "raw_text": "Force equals mass times acceleration."},
        ]
        canonical_doc, paper_ing_job = sync_paper_inspection_to_canonical_and_ingestion(
            inspection_job=None,
            summary=summary,
            file_sha256="a" * 64,
            page_signatures=page_sigs,
            user=self.teacher,
        )

        self.assertIsNotNone(canonical_doc)
        self.assertIsNotNone(paper_ing_job)
        self.assertEqual(paper_ing_job.source_origin, IngestionSourceOrigin.PAPER_CREATION)
        self.assertEqual(paper_ing_job.status, JobStatus.COMPLETED)
        self.assertEqual(paper_ing_job.pages.count(), 2)
        self.assertEqual(PageFingerprint.objects.filter(canonical_pdf=canonical_doc).count(), 2)

        # Background Google Drive diagram update enriches CanonicalPdfDocument + ExtractedPage
        update_canonical_diagrams_from_paper(
            canonical_doc.id,
            [
                {
                    "figure_id": "fig_p2_1",
                    "page_number": 2,
                    "caption": "Free body diagram",
                    "drive_file_id": "drv_999",
                    "web_view_link": "https://drive.google.com/uc?id=drv_999",
                }
            ],
        )
        canonical_doc.refresh_from_db()
        self.assertEqual(canonical_doc.diagrams_json[0]["drive_file_id"], "drv_999")

        # 3. Teacher calls Data Ingestion list -> sees ONLY explicit_job, NEVER paper_ing_job
        self.client.force_authenticate(user=self.teacher)
        res_t = self.client.get("/api/ingest/jobs/")
        self.assertEqual(res_t.status_code, 200)
        t_ids = [item["id"] for item in res_t.data]
        self.assertIn(explicit_job.id, t_ids)
        self.assertNotIn(paper_ing_job.id, t_ids)

        # Teacher also cannot access paper_ing_job detail or enqueue it
        res_det = self.client.get(f"/api/ingest/jobs/{paper_ing_job.id}/")
        self.assertEqual(res_det.status_code, 404)

        # 4. Super Admin sees BOTH explicit_job and paper_ing_job, and can filter by source_origin
        self.client.force_authenticate(user=self.super_admin)
        res_sa = self.client.get("/api/ingest/jobs/")
        self.assertEqual(res_sa.status_code, 200)
        sa_ids = [item["id"] for item in res_sa.data]
        self.assertIn(explicit_job.id, sa_ids)
        self.assertIn(paper_ing_job.id, sa_ids)

        res_sa_pc = self.client.get("/api/ingest/jobs/?source_origin=PAPER_CREATION")
        self.assertEqual(res_sa_pc.status_code, 200)
        self.assertEqual([item["id"] for item in res_sa_pc.data], [paper_ing_job.id])

        # 5. Queue worker never picks up PAPER_CREATION jobs
        IngestionJob.objects.create(
            uploaded_by=self.teacher,
            school=self.school,
            source_origin=IngestionSourceOrigin.PAPER_CREATION,
            title="Should Not Queue",
            status=JobStatus.PENDING,
        )
        self.assertIsNone(IngestionQueueWorker._acquire_next_job())

    def test_explicit_ingestion_syncs_to_canonical_document(self):
        from content_ingestion.canonical_service import sync_explicit_ingestion_job_to_canonical
        from content_ingestion.models import CanonicalPdfDocument, ExtractedChapter, PageFingerprint

        job = IngestionJob.objects.create(
            uploaded_by=self.super_admin,
            source_origin="EXPLICIT_INGESTION",
            file_sha256="b" * 64,
            title="Chemistry Textbook",
            subject="Chemistry",
            academic_level="Class 12",
            board="CBSE",
            status=JobStatus.COMPLETED,
            total_pages=1,
            processed_pages=1,
        )
        ch = ExtractedChapter.objects.create(job=job, chapter_number=1, title="Solutions", start_page=1, end_page=1)
        ExtractedPage.objects.create(
            job=job,
            chapter=ch,
            page_number=1,
            raw_text="Raoult's Law states that partial vapour pressure is proportional to mole fraction.",
            structured_content=[
                {
                    "type": "DIAGRAM",
                    "heading": "Vapour Pressure Curve",
                    "image_path": "https://drive.google.com/uc?id=drv_chem1",
                    "image_caption": "Raoult's Law Graph",
                }
            ],
        )

        cdoc = sync_explicit_ingestion_job_to_canonical(job)
        self.assertIsNotNone(cdoc)
        self.assertEqual(cdoc.file_sha256, "b" * 64)
        self.assertIn("Raoult's Law", cdoc.full_text)
        self.assertEqual(len(cdoc.diagrams_json), 1)
        self.assertEqual(cdoc.diagrams_json[0]["web_view_link"], "https://drive.google.com/uc?id=drv_chem1")
        self.assertEqual(PageFingerprint.objects.filter(canonical_pdf=cdoc).count(), 1)
        job.refresh_from_db()
        self.assertEqual(job.canonical_pdf_id, cdoc.id)


class Phase2DeduplicationAndPartialDiffTests(APITestCase):
    """Phase 2: Cross-pipeline exact & page-level partial-diff PDF reuse."""

    @classmethod
    def setUpTestData(cls):
        from schools.models import School
        from users.capability_defaults import (
            grant_super_admin_defaults,
            grant_teacher_defaults,
        )
        from users.models import User

        cls.school_a = School.objects.create(name="Alpha Academy")
        cls.school_b = School.objects.create(name="Beta Convent")
        cls.super_admin = User.objects.create_user(
            username="p2_sa", password="password123", email="p2sa@test.org"
        )
        grant_super_admin_defaults(cls.super_admin)

        cls.teacher_a = User.objects.create_user(
            username="p2_ta", password="password123", email="p2ta@alpha.org", school=cls.school_a
        )
        grant_teacher_defaults(cls.teacher_a, granted_by=cls.super_admin)

        cls.teacher_b = User.objects.create_user(
            username="p2_tb", password="password123", email="p2tb@beta.org", school=cls.school_b
        )
        grant_teacher_defaults(cls.teacher_b, granted_by=cls.super_admin)

    def _build_pdf_bytes(self, page_texts: list[str]) -> bytes:
        import pymupdf

        doc = pymupdf.open()
        for txt in page_texts:
            pg = doc.new_page()
            pg.insert_text((72, 72), txt)
        data = doc.tobytes()
        doc.close()
        return data

    def test_paper_creation_reuses_explicit_ingestion_and_drive_diagrams_silently(self):
        from unittest.mock import patch
        from django.core.files.uploadedfile import SimpleUploadedFile
        from content_ingestion.canonical_service import (
            compute_file_sha256,
            extract_page_signatures_from_pdf,
            sync_explicit_ingestion_job_to_canonical,
        )
        from content_ingestion.models import ExtractedChapter
        import tempfile, os

        pdf_bytes = self._build_pdf_bytes([
            "Newton First Law of Motion: Every object remains at rest or uniform motion unless acted on by external force.",
            "Newton Second Law of Motion: Force equals mass times acceleration F = ma with clear vector diagrams.",
        ])
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tf:
            tf.write(pdf_bytes)
            tmp_path = tf.name
        try:
            sha = compute_file_sha256(file_path=tmp_path)
            sigs = extract_page_signatures_from_pdf(tmp_path)
        finally:
            os.remove(tmp_path)

        exp_job = IngestionJob.objects.create(
            uploaded_by=self.super_admin,
            source_origin="EXPLICIT_INGESTION",
            file_sha256=sha,
            title="Classical Mechanics",
            subject="Physics",
            status=JobStatus.COMPLETED,
            total_pages=2,
            processed_pages=2,
            metadata={
                "page_signatures": [
                    {k: v for k, v in s.items() if k != "raw_text"} for s in sigs
                ]
            },
        )
        ch = ExtractedChapter.objects.create(
            job=exp_job, chapter_number=1, title="Laws of Motion", start_page=1, end_page=2
        )
        ExtractedPage.objects.create(
            job=exp_job,
            chapter=ch,
            page_number=1,
            raw_text="Newton First Law of Motion: inertia and balanced forces.",
            structured_content=[{"type": "PARAGRAPH", "heading": "Law 1", "text": "Inertia definition"}],
        )
        ExtractedPage.objects.create(
            job=exp_job,
            chapter=ch,
            page_number=2,
            raw_text="Newton Second Law of Motion: F = ma.",
            structured_content=[
                {
                    "type": "DIAGRAM",
                    "heading": "Free Body Diagram",
                    "image_path": "https://drive.google.com/file/d/AbCdEfGhIjKlMnOpQrStUv/view",
                    "image_caption": "Block on inclined plane",
                }
            ],
        )
        cdoc = sync_explicit_ingestion_job_to_canonical(exp_job)
        self.assertIsNotNone(cdoc)

        # Teacher B from another school uploads the exact same PDF under a new filename
        self.client.force_authenticate(user=self.teacher_b)
        uploaded = SimpleUploadedFile(
            "teacher_b_secret_upload.pdf", pdf_bytes, content_type="application/pdf"
        )
        with patch(
            "papers.services.pdf_harvester.PdfInspectionService.inspect_pdf",
            side_effect=AssertionError("Exact canonical match must skip PDF inspection!"),
        ):
            res = self.client.post(
                "/api/papers/inspect-pdf/",
                {"file": uploaded},
                format="multipart",
            )

        self.assertEqual(res.status_code, 200)
        self.assertIn("Newton First Law of Motion", res.data["full_text"])
        self.assertEqual(len(res.data["figures"]), 1)
        fig = res.data["figures"][0]
        self.assertEqual(fig["drive_file_id"], "AbCdEfGhIjKlMnOpQrStUv")
        self.assertNotIn("Alpha Academy", str(res.data))
        self.assertNotIn("p2_sa", str(res.data))

        # Diagram asset proxy should serve the reused Drive figure by canonical lookup
        fig_id = fig["figure_id"]
        with patch("content_ingestion.storage.drive_client.GoogleDriveClient.is_configured", True), \
             patch("content_ingestion.storage.drive_client.GoogleDriveClient.download_bytes", return_value=b"\x89PNG\r\n\x1a\nfakepng"):
            asset_res = self.client.get(f"/api/papers/diagram-asset/{fig_id}/")
        self.assertEqual(asset_res.status_code, 200)
        self.assertEqual(asset_res.content, b"\x89PNG\r\n\x1a\nfakepng")

    def test_data_ingestion_exact_reuse_from_paper_creation_skips_worker(self):
        from unittest.mock import patch
        from django.core.files.uploadedfile import SimpleUploadedFile

        pdf_bytes = self._build_pdf_bytes([
            "Thermodynamics Zeroth Law establishes thermal equilibrium between systems.",
            "First Law of Thermodynamics relates internal energy heat and work done.",
        ])

        # Teacher A inspects during paper creation
        self.client.force_authenticate(user=self.teacher_a)
        res_p = self.client.post(
            "/api/papers/inspect-pdf/",
            {"file": SimpleUploadedFile("thermo_paper.pdf", pdf_bytes, content_type="application/pdf")},
            format="multipart",
        )
        self.assertEqual(res_p.status_code, 200)

        # Super Admin uploads same PDF into Data Ingestion under another title/filename
        self.client.force_authenticate(user=self.super_admin)
        with patch("content_ingestion.views.IngestionQueueWorker.trigger_worker") as mock_trigger:
            res_ing = self.client.post(
                "/api/ingest/jobs/",
                {
                    "title": "Renamed Thermodynamics Book",
                    "document_kind": "TEXTBOOK",
                    "source_file": SimpleUploadedFile("renamed_thermo.pdf", pdf_bytes, content_type="application/pdf"),
                },
                format="multipart",
            )
        self.assertEqual(res_ing.status_code, 201)
        mock_trigger.assert_not_called()
        created_job = IngestionJob.objects.get(pk=res_ing.data["id"])
        self.assertEqual(created_job.status, JobStatus.COMPLETED)
        self.assertEqual(created_job.processed_pages, 2)
        self.assertEqual(created_job.pages.count(), 2)

    def test_partial_diff_paper_creation_extracts_only_changed_page(self):
        from unittest.mock import patch
        import tempfile, os
        from content_ingestion.canonical_service import inspect_paper_pdf_with_dedup
        from papers.services.pdf_harvester import PdfInspectionService

        v1_bytes = self._build_pdf_bytes([
            "Chapter 1: Cell Biology basics and prokaryotic structure across organisms.",
            "Page 2: Mitochondria powerhouse ATP synthesis inner membrane cristae.",
            "Page 3: Original Chloroplast thylakoid light reaction equations and stroma.",
            "Page 4: Golgi apparatus packaging transport vesicles summary notes.",
        ])
        v2_bytes = self._build_pdf_bytes([
            "Chapter 1: Cell Biology basics and prokaryotic structure across organisms.",
            "Page 2: Mitochondria powerhouse ATP synthesis inner membrane cristae.",
            "Page 3 UPDATED: School Quiz Custom Section added on Chloroplast Enzymes.",
            "Page 4: Golgi apparatus packaging transport vesicles summary notes.",
        ])

        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as f1, \
             tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as f2:
            f1.write(v1_bytes)
            f2.write(v2_bytes)
            p1, p2 = f1.name, f2.name

        try:
            summary1, cdoc1, mtype1 = inspect_paper_pdf_with_dedup(
                file_path=p1, filename="bio_v1.pdf", user=self.teacher_a
            )
            self.assertEqual(mtype1, "NONE")
            self.assertIsNotNone(cdoc1)

            seen_precomputed = {}
            orig_inspect = PdfInspectionService.inspect_pdf

            def spy_inspect(*args, **kwargs):
                seen_precomputed.update(kwargs.get("precomputed_pages") or {})
                return orig_inspect(*args, **kwargs)

            with patch(
                "papers.services.pdf_harvester.PdfInspectionService.inspect_pdf",
                side_effect=spy_inspect,
            ):
                summary2, cdoc2, mtype2 = inspect_paper_pdf_with_dedup(
                    file_path=p2, filename="bio_v2_edited.pdf", user=self.teacher_b
                )

            self.assertEqual(mtype2, "PARTIAL")
            self.assertEqual(sorted(seen_precomputed.keys()), [1, 2, 4])
            self.assertEqual(summary2["page_count"], 4)
            self.assertIn("School Quiz Custom Section", summary2["full_text"])
            self.assertIn("Mitochondria powerhouse", summary2["full_text"])
            self.assertNotEqual(cdoc1.id, cdoc2.id)
        finally:
            os.remove(p1)
            os.remove(p2)

    def test_partial_diff_data_ingestion_and_webhook_merge(self):
        from unittest.mock import patch
        from django.core.files.uploadedfile import SimpleUploadedFile
        from content_ingestion.canonical_service import (
            compute_file_sha256,
            extract_page_signatures_from_pdf,
            sync_paper_inspection_to_canonical_and_ingestion,
        )
        import tempfile, os

        base_bytes = self._build_pdf_bytes([
            "Unit 1 Optics reflection laws plane mirror image formation details.",
            "Unit 2 Refraction Snell law refractive index medium transitions.",
            "Unit 3 Original Total Internal Reflection prism optical fiber examples.",
            "Unit 4 Lens formula magnification power of lens numerical problems.",
        ])
        mod_bytes = self._build_pdf_bytes([
            "Unit 1 Optics reflection laws plane mirror image formation details.",
            "Unit 2 Refraction Snell law refractive index medium transitions.",
            "Unit 3 MODIFIED School Practice Set on Dispersion and Rainbow.",
            "Unit 4 Lens formula magnification power of lens numerical problems.",
        ])

        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tf:
            tf.write(base_bytes)
            tmp_p = tf.name
        try:
            sha1 = compute_file_sha256(file_path=tmp_p)
            sigs1 = extract_page_signatures_from_pdf(tmp_p)
        finally:
            os.remove(tmp_p)

        sync_paper_inspection_to_canonical_and_ingestion(
            inspection_job=None,
            summary={
                "filename": "optics_base.pdf",
                "page_count": 4,
                "word_count": 40,
                "full_text": "\n\n".join(
                    f"--- [Page {s['page_number']}] ---\n{s['raw_text']}" for s in sigs1
                ),
                "detected_figures": [],
            },
            file_sha256=sha1,
            page_signatures=sigs1,
            user=self.teacher_a,
        )

        # Upload modified PDF to Data Ingestion
        self.client.force_authenticate(user=self.super_admin)
        with patch("content_ingestion.views.IngestionQueueWorker.trigger_worker") as mock_trigger:
            res_up = self.client.post(
                "/api/ingest/jobs/",
                {
                    "title": "Optics Edited",
                    "document_kind": "TEXTBOOK",
                    "source_file": SimpleUploadedFile("optics_edited.pdf", mod_bytes, content_type="application/pdf"),
                },
                format="multipart",
            )
        self.assertEqual(res_up.status_code, 201)
        mock_trigger.assert_called_once()
        job2 = IngestionJob.objects.get(pk=res_up.data["id"])
        self.assertEqual(job2.status, JobStatus.PENDING)
        self.assertEqual(job2.processed_pages, 3)
        self.assertEqual(job2.metadata.get("reused_page_numbers"), [1, 2, 4])
        self.assertEqual(job2.metadata.get("extract_page_numbers"), [3])

        # Progress webhook tells worker pages [1, 2, 4] are already stored
        secret = "test_p2_webhook_secret_key"

        def _post_signed(payload_dict: dict):
            raw = json.dumps(payload_dict).encode("utf-8")
            now_ts = int(time.time())
            sig = hmac.new(
                secret.encode("utf-8"), f"{now_ts}.".encode("utf-8") + raw, hashlib.sha256
            ).hexdigest()
            return self.client.post(
                f"/api/ingest/jobs/{job2.id}/webhook/",
                data=raw,
                content_type="application/json",
                HTTP_X_INGESTION_SIGNATURE=f"sha256={sig}",
                HTTP_X_INGESTION_TIMESTAMP=str(now_ts),
            )

        with override_settings(INGESTION_WEBHOOK_SECRET=secret, DEBUG=False):
            prog_res = _post_signed(
                {"status": "PROGRESS", "processed_pages": 0, "total_pages": 4, "current_stage": "Starting"}
            )
            self.assertEqual(prog_res.status_code, 200)
            self.assertEqual(prog_res.data["stored_pages"], [1, 2, 4])

            # Worker sends back ONLY page 3 with partial_pages=True
            done_res = _post_signed(
                {
                    "status": "COMPLETED",
                    "partial_pages": True,
                    "total_pages": 4,
                    "pages": [
                        {
                            "page_number": 3,
                            "raw_text": "Unit 3 MODIFIED School Practice Set on Dispersion and Rainbow.",
                            "sections": [
                                {
                                    "type": "PARAGRAPH",
                                    "heading": "Dispersion",
                                    "text": "Unit 3 MODIFIED School Practice Set on Dispersion and Rainbow.",
                                }
                            ],
                        }
                    ],
                    "chapters": [],
                }
            )
            self.assertEqual(done_res.status_code, 200)
        job2.refresh_from_db()
        self.assertEqual(job2.status, JobStatus.COMPLETED)
        self.assertEqual(job2.processed_pages, 4)
        self.assertEqual(job2.pages.count(), 4)
        p2_text = job2.pages.get(page_number=2).raw_text
        p3_text = job2.pages.get(page_number=3).raw_text
        self.assertIn("Snell law", p2_text)
        self.assertIn("Dispersion and Rainbow", p3_text)


class Phase3QuestionPoolAndMultiSetTests(APITestCase):
    """Phase 3: Global format-aware question pool & multi-set incremental reuse."""

    @classmethod
    def setUpTestData(cls):
        from schools.models import School
        from users.capability_defaults import grant_super_admin_defaults, grant_teacher_defaults
        from users.models import User

        cls.school_a = School.objects.create(name="Gamma Public School")
        cls.school_b = School.objects.create(name="Delta Valley School")
        cls.super_admin = User.objects.create_user(
            username="p3_sa", password="password123", email="p3sa@test.org"
        )
        grant_super_admin_defaults(cls.super_admin)

        cls.teacher_a = User.objects.create_user(
            username="p3_ta", password="password123", email="p3ta@gamma.org", school=cls.school_a
        )
        grant_teacher_defaults(cls.teacher_a, granted_by=cls.super_admin)

        cls.teacher_b = User.objects.create_user(
            username="p3_tb", password="password123", email="p3tb@delta.org", school=cls.school_b
        )
        grant_teacher_defaults(cls.teacher_b, granted_by=cls.super_admin)

    def _create_canonical_pdf_paper(self, *, user, school, sha_hex: str, title: str):
        from content_ingestion.models import CanonicalPdfDocument
        from papers.models import Paper

        cdoc, _ = CanonicalPdfDocument.objects.get_or_create(
            file_sha256=sha_hex,
            defaults={
                "title": "Electrostatics Notes",
                "subject": "Physics",
                "total_pages": 2,
                "word_count": 200,
                "full_text": "--- [Page 1] ---\nCoulomb Law force between point charges F = k q1 q2 / r^2.",
                "is_fully_extracted": True,
            },
        )
        paper = Paper.objects.create(
            title=title,
            created_by=user,
            school=school,
            subjects=["Physics"],
            total_question_count=5,
            specifications={
                "source_mode": "pdf",
                "pdf_filename": f"{title}.pdf",
                "extracted_text": cdoc.full_text,
                "canonical_pdf_id": str(cdoc.id),
                "file_sha256": sha_hex,
            },
        )
        return cdoc, paper

    def _make_drafts(self, count: int, *, q_type: str = "MCQ", marks: float = 1.0, prefix: str = "Q", difficulty: str = "MEDIUM"):
        from generation.services.llm_generation import QuestionDraft

        drafts = []
        for i in range(1, count + 1):
            is_mcq = q_type == "MCQ"
            drafts.append(
                QuestionDraft(
                    question_text=f"{prefix} #{i}: State principle of {prefix.lower()} item {i} in electrostatics.",
                    question_type=q_type,
                    difficulty=difficulty,
                    learner_level="INTERMEDIATE",
                    marks=marks,
                    options={"A": f"Opt A {i}", "B": f"Opt B {i}", "C": f"Opt C {i}", "D": f"Opt D {i}"} if is_mcq else None,
                    correct_answer="A" if is_mcq else f"Expected answer for {prefix} #{i}",
                )
            )
        return drafts

    def test_over_cached_subset_reuses_globally_with_zero_llm_calls(self):
        from unittest.mock import patch
        from content_ingestion.models import PdfQuestionPoolItem

        cdoc, paper_a = self._create_canonical_pdf_paper(
            user=self.teacher_a, school=self.school_a, sha_hex="1" * 64, title="PaperA_10MCQ"
        )
        _, paper_b = self._create_canonical_pdf_paper(
            user=self.teacher_b, school=self.school_b, sha_hex="1" * 64, title="PaperB_5MCQ"
        )

        self.client.force_authenticate(user=self.teacher_a)
        with patch(
            "generation.services.llm_generation.LLMQuestionGenerationService.generate_questions",
            return_value=self._make_drafts(10, q_type="MCQ", marks=1.0, prefix="AlphaMCQ"),
        ):
            res_a = self.client.post(
                f"/api/papers/{paper_a.id}/select-questions/",
                {"question_type": "MCQ", "quantity": 10, "marks_per_question": 1, "difficulty": "MEDIUM"},
                format="json",
            )
        self.assertEqual(res_a.status_code, 200)
        self.assertEqual(len(res_a.data["questions"]), 10)
        self.assertEqual(PdfQuestionPoolItem.objects.filter(canonical_pdf=cdoc).count(), 10)

        # School B teacher requests only 5 MCQs -> 0 LLM calls + no donor info leaked
        self.client.force_authenticate(user=self.teacher_b)
        with patch(
            "generation.services.llm_generation.LLMQuestionGenerationService.generate_questions",
            side_effect=AssertionError("Pool hit must not call LLM!"),
        ):
            res_b = self.client.post(
                f"/api/papers/{paper_b.id}/select-questions/",
                {"question_type": "MCQ", "quantity": 5, "marks_per_question": 1, "difficulty": "MEDIUM"},
                format="json",
            )
        self.assertEqual(res_b.status_code, 200)
        self.assertEqual(len(res_b.data["questions"]), 5)
        for q in res_b.data["questions"]:
            self.assertEqual(q["question_type"], "MCQ")
        self.assertNotIn("Gamma Public School", str(res_b.data))
        self.assertNotIn("p3_ta", str(res_b.data))

    def test_incremental_deficit_fill_reuses_5_and_generates_only_5(self):
        from unittest.mock import patch
        from content_ingestion.models import PdfQuestionPoolItem

        cdoc, paper_a = self._create_canonical_pdf_paper(
            user=self.teacher_a, school=self.school_a, sha_hex="2" * 64, title="PaperA_5MCQ"
        )
        _, paper_b = self._create_canonical_pdf_paper(
            user=self.teacher_b, school=self.school_b, sha_hex="2" * 64, title="PaperB_10MCQ"
        )

        # Teacher A creates 5 MCQs
        self.client.force_authenticate(user=self.teacher_a)
        with patch(
            "generation.services.llm_generation.LLMQuestionGenerationService.generate_questions",
            return_value=self._make_drafts(5, q_type="MCQ", marks=1.0, prefix="BatchOne"),
        ):
            res_a = self.client.post(
                f"/api/papers/{paper_a.id}/select-questions/",
                {"question_type": "MCQ", "quantity": 5, "marks_per_question": 1, "difficulty": "MEDIUM"},
                format="json",
            )
        self.assertEqual(res_a.status_code, 200)

        # Teacher B asks for 10 MCQs -> LLM must be asked ONLY for the 5 missing MCQs
        captured_constraints = {}

        def _fake_generate(self_svc, chapter=None, constraints=None, **kwargs):
            captured_constraints.update(constraints or {})
            return self._make_drafts(5, q_type="MCQ", marks=1.0, prefix="BatchTwo")

        self.client.force_authenticate(user=self.teacher_b)
        with patch(
            "generation.services.llm_generation.LLMQuestionGenerationService.generate_questions",
            autospec=True,
            side_effect=_fake_generate,
        ):
            res_b = self.client.post(
                f"/api/papers/{paper_b.id}/select-questions/",
                {"question_type": "MCQ", "quantity": 10, "marks_per_question": 1, "difficulty": "MEDIUM"},
                format="json",
            )
        self.assertEqual(res_b.status_code, 200)
        self.assertEqual(len(res_b.data["questions"]), 10)
        self.assertEqual(captured_constraints.get("quantity"), 5)
        self.assertEqual(len(captured_constraints.get("previously_generated") or []), 5)
        self.assertEqual(PdfQuestionPoolItem.objects.filter(canonical_pdf=cdoc).count(), 10)

        # Next teacher asking for 10 MCQs -> 0 LLM calls
        with patch(
            "generation.services.llm_generation.LLMQuestionGenerationService.generate_questions",
            side_effect=AssertionError("All 10 MCQs are now cached!"),
        ):
            res_c = self.client.post(
                f"/api/papers/{paper_b.id}/select-questions/",
                {"question_type": "MCQ", "quantity": 10, "marks_per_question": 1, "difficulty": "MEDIUM"},
                format="json",
            )
        self.assertEqual(res_c.status_code, 200)
        self.assertEqual(len(res_c.data["questions"]), 10)

    def test_format_mismatch_and_mixed_rubric_bucket_reuse(self):
        from unittest.mock import patch

        cdoc, paper_a = self._create_canonical_pdf_paper(
            user=self.teacher_a, school=self.school_a, sha_hex="3" * 64, title="PaperA_SA"
        )
        _, paper_b = self._create_canonical_pdf_paper(
            user=self.teacher_b, school=self.school_b, sha_hex="3" * 64, title="PaperB_LA"
        )

        # Cache 6 SHORT_ANSWER (2M)
        self.client.force_authenticate(user=self.teacher_a)
        with patch(
            "generation.services.llm_generation.LLMQuestionGenerationService.generate_questions",
            return_value=self._make_drafts(6, q_type="SHORT_ANSWER", marks=2.0, prefix="ShortQ"),
        ):
            res_a = self.client.post(
                f"/api/papers/{paper_a.id}/select-questions/",
                {"question_type": "SHORT_ANSWER", "quantity": 6, "marks_per_question": 2, "difficulty": "MEDIUM"},
                format="json",
            )
        self.assertEqual(res_a.status_code, 200)

        # Teacher B requests 4 LONG_ANSWER (5M) -> 0 SHORT_ANSWER reused; all 4 generated
        la_calls = []

        def _fake_la(self_svc, chapter=None, constraints=None, **kwargs):
            la_calls.append(dict(constraints or {}))
            return self._make_drafts(4, q_type="LONG_ANSWER", marks=5.0, prefix="LongQ")

        self.client.force_authenticate(user=self.teacher_b)
        with patch(
            "generation.services.llm_generation.LLMQuestionGenerationService.generate_questions",
            autospec=True,
            side_effect=_fake_la,
        ):
            res_b = self.client.post(
                f"/api/papers/{paper_b.id}/select-questions/",
                {"question_type": "LONG_ANSWER", "quantity": 4, "marks_per_question": 5, "difficulty": "MEDIUM"},
                format="json",
            )
        self.assertEqual(res_b.status_code, 200)
        self.assertEqual(len(res_b.data["questions"]), 4)
        self.assertEqual(la_calls[0]["quantity"], 4)
        self.assertTrue(all(q["question_type"] == "LONG_ANSWER" for q in res_b.data["questions"]))

        # Mixed mark_distribution: 3 SHORT_ANSWER (2M - cached!) + 2 MCQ (1M - missing!)
        mixed_calls = []

        def _fake_mixed(self_svc, chapter=None, constraints=None, **kwargs):
            mixed_calls.append(dict(constraints or {}))
            return self._make_drafts(2, q_type="MCQ", marks=1.0, prefix="MixMCQ")

        with patch(
            "generation.services.llm_generation.LLMQuestionGenerationService.generate_questions",
            autospec=True,
            side_effect=_fake_mixed,
        ):
            res_mix = self.client.post(
                f"/api/papers/{paper_b.id}/select-questions/",
                {
                    "difficulty": "MEDIUM",
                    "mark_distribution": [
                        {"marks": 2, "count": 3, "question_types": ["SHORT_ANSWER"]},
                        {"marks": 1, "count": 2, "question_types": ["MCQ"]},
                    ],
                },
                format="json",
            )
        self.assertEqual(res_mix.status_code, 200)
        self.assertEqual(len(res_mix.data["questions"]), 5)
        self.assertEqual(len(mixed_calls), 1)
        self.assertEqual(mixed_calls[0]["quantity"], 2)
        self.assertEqual(mixed_calls[0]["question_type"], "MCQ")

    def test_multi_set_incremental_reuse_3_cached_to_6_requested(self):
        from unittest.mock import patch
        from content_ingestion.models import PdfQuestionPoolItem
        from papers.services.tiered_generation import generate_tier_versions_for_paper

        cdoc, paper_a = self._create_canonical_pdf_paper(
            user=self.teacher_a, school=self.school_a, sha_hex="4" * 64, title="PaperA_Sets3"
        )
        _, paper_b = self._create_canonical_pdf_paper(
            user=self.teacher_b, school=self.school_b, sha_hex="4" * 64, title="PaperB_Sets6"
        )
        _, paper_c = self._create_canonical_pdf_paper(
            user=self.teacher_b, school=self.school_b, sha_hex="4" * 64, title="PaperC_Sets6"
        )

        # Mock paraphrasing so each requested variant generates unique stems cleanly
        def _fake_paraphrase(master_qs, *, variants_per_question=3, **kwargs):
            out = {}
            for idx, q in enumerate(master_qs):
                out[idx] = [
                    {
                        "question_text": f"[Var {v_num}] {q['question_text']}",
                        "options": q.get("options"),
                        "correct_answer": q.get("correct_answer", ""),
                        "variant_mode": "PARAPHRASED",
                        "inversion_applied": False,
                    }
                    for v_num in range(1, variants_per_question + 1)
                ]
            return out

        base_cons = {
            "question_type": "MCQ",
            "quantity": 4,
            "marks_per_question": 1.0,
        }

        # Teacher A generates Tier 5 with 3 sets (Set 1, Set 2, Set 3)
        with patch(
            "generation.services.llm_generation.LLMQuestionGenerationService.generate_questions",
            return_value=self._make_drafts(4, q_type="MCQ", marks=1.0, prefix="SetMaster", difficulty="MEDIUM"),
        ), patch(
            "generation.services.tier_variant_engine.ParaphraseAndInversionService.generate_question_variants_map",
            side_effect=_fake_paraphrase,
        ):
            res_1 = generate_tier_versions_for_paper(
                paper=paper_a,
                tier=5,
                variant_count=3,
                base_constraints=base_cons,
                user=self.teacher_a,
                extracted_text=cdoc.full_text,
            )
        self.assertEqual(res_1["variant_count"], 3)
        self.assertEqual(PdfQuestionPoolItem.objects.filter(canonical_pdf=cdoc, set_group_index=1).count(), 4)
        self.assertEqual(PdfQuestionPoolItem.objects.filter(canonical_pdf=cdoc, set_group_index=2).count(), 4)
        self.assertEqual(PdfQuestionPoolItem.objects.filter(canonical_pdf=cdoc, set_group_index=3).count(), 4)

        # Capture Teacher A's Set 2 snapshot questions
        p1_set2_texts = sorted(
            q["question_text"]
            for q in paper_a.versions.get(proficiency_tier=5, variant_index=2).question_snapshot
        )

        # Teacher B generates Tier 5 with 6 sets -> 0 baseline LLM calls + paraphrases ONLY sets 4..6
        paraphrase_calls = []

        def _spy_paraphrase(master_qs, *, variants_per_question=3, **kwargs):
            paraphrase_calls.append({"q_count": len(master_qs), "variants_per_question": variants_per_question})
            return {
                idx: [
                    {
                        "question_text": f"[ExtraSetVar {v_num}] {q['question_text']}",
                        "options": q.get("options"),
                        "correct_answer": q.get("correct_answer", ""),
                        "variant_mode": "PARAPHRASED",
                        "inversion_applied": False,
                    }
                    for v_num in range(1, variants_per_question + 1)
                ]
                for idx, q in enumerate(master_qs)
            }

        with patch(
            "generation.services.llm_generation.LLMQuestionGenerationService.generate_questions",
            side_effect=AssertionError("Master questions are already cached!"),
        ), patch(
            "generation.services.tier_variant_engine.ParaphraseAndInversionService.generate_question_variants_map",
            side_effect=_spy_paraphrase,
        ):
            res_2 = generate_tier_versions_for_paper(
                paper=paper_b,
                tier=5,
                variant_count=6,
                base_constraints=base_cons,
                user=self.teacher_b,
                extracted_text=cdoc.full_text,
            )

        self.assertEqual(res_2["variant_count"], 6)
        self.assertEqual(len(paraphrase_calls), 1)
        # Only 3 new sets (4, 5, 6) were needed -> variants_per_question capped to <= 3
        self.assertLessEqual(paraphrase_calls[0]["variants_per_question"], 3)
        p2_set2_texts = sorted(
            q["question_text"]
            for q in paper_b.versions.get(proficiency_tier=5, variant_index=2).question_snapshot
        )
        self.assertEqual(p1_set2_texts, p2_set2_texts)
        self.assertEqual(PdfQuestionPoolItem.objects.filter(canonical_pdf=cdoc, set_group_index=6).count(), 4)

        # Teacher C requests 6 sets -> ALL 6 sets come directly from cache (0 LLM + 0 Paraphrase calls)
        with patch(
            "generation.services.llm_generation.LLMQuestionGenerationService.generate_questions",
            side_effect=AssertionError("Should not generate!"),
        ), patch(
            "generation.services.tier_variant_engine.ParaphraseAndInversionService.generate_question_variants_map",
            side_effect=AssertionError("All 6 sets are already cached!"),
        ):
            res_3 = generate_tier_versions_for_paper(
                paper=paper_c,
                tier=5,
                variant_count=6,
                base_constraints=base_cons,
                user=self.teacher_b,
                extracted_text=cdoc.full_text,
            )
        self.assertEqual(res_3["variant_count"], 6)

    def test_all_detected_diagrams_archived_while_paper_uses_only_selected(self):
        import tempfile, os, base64
        from unittest.mock import patch
        from django.core.files.uploadedfile import SimpleUploadedFile
        from content_ingestion.canonical_service import inspect_paper_pdf_with_dedup
        from content_ingestion.models import CanonicalPdfDocument, PageFingerprint
        from papers.models import Paper
        from papers.services.pdf_harvester import PdfInspectionService

        import pymupdf
        doc_tmp = pymupdf.open()
        pg_tmp = doc_tmp.new_page()
        pg_tmp.insert_text((72, 72), "Page 1: Ray optics concave mirror focal length diagram and convex lens formula.")
        pdf_bytes = doc_tmp.tobytes()
        doc_tmp.close()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tf:
            tf.write(pdf_bytes)
            tmp_path = tf.name

        try:
            dummy_png = b"\x89PNG\r\n\x1a\nfake_png_bytes_for_test"
            thumb_b64 = base64.b64encode(dummy_png).decode("utf-8")
            fake_figs = [
                {
                    "figure_id": "fig_all_1",
                    "page_number": 1,
                    "width": 200,
                    "height": 150,
                    "caption": "Fig 1: Concave Mirror",
                    "thumbnail_b64": thumb_b64,
                    "mime_type": "image/png",
                },
                {
                    "figure_id": "fig_all_2",
                    "page_number": 1,
                    "width": 220,
                    "height": 160,
                    "caption": "Fig 2: Convex Lens",
                    "thumbnail_b64": thumb_b64,
                    "mime_type": "image/png",
                },
                {
                    "figure_id": "fig_all_3",
                    "page_number": 1,
                    "width": 240,
                    "height": 170,
                    "caption": "Fig 3: Prism Dispersion",
                    "thumbnail_b64": thumb_b64,
                    "mime_type": "image/png",
                },
            ]
            # Write figure bytes into scratch dir as inspect_pdf does
            insp_summary = {
                "filename": "optics_figs.pdf",
                "detected_title": "Optics Figs",
                "detected_subject": "Physics",
                "page_count": 1,
                "word_count": 12,
                "full_text": "--- [Page 1] ---\nRay optics concave mirror focal length diagram.",
                "extracted_text": "--- [Page 1] ---\nRay optics concave mirror focal length diagram.",
                "figure_count": 3,
                "figures": list(fake_figs),
                "detected_figures": list(fake_figs),
            }

            def _fake_inspect_with_scratch(*args, **kwargs):
                iid = "testallfigs01"
                s_dir = PdfInspectionService._get_inspection_scratch_dir(iid)
                for f in fake_figs:
                    with open(os.path.join(s_dir, f"{f['figure_id']}.png"), "wb") as fp:
                        fp.write(dummy_png)
                payload = {**insp_summary, "inspection_id": iid}
                PdfInspectionService._inspection_cache[iid] = {**payload, "high_res_images": {}, "scratch_dir": s_dir}
                return payload

            def _fake_drive_upload(self_drv, data, destination_name="", mime_type="image/png", folder_path=None):
                fid_tag = destination_name.split("fig_all_")[-1].split(".")[0]
                return {
                    "file_id": f"drv_id_{fid_tag}",
                    "web_view_link": f"https://drive.google.com/file/d/drv_id_{fid_tag}/view",
                }

            # Step 1: Inspection syncs all 3 diagrams + uploads all 3 synchronously in test via upload_all_figures_to_drive
            with patch(
                "papers.services.pdf_harvester.PdfInspectionService.inspect_pdf",
                side_effect=_fake_inspect_with_scratch,
            ), patch(
                "content_ingestion.storage.drive_client.GoogleDriveClient.is_configured",
                False,
            ):
                summary1, cdoc, _ = inspect_paper_pdf_with_dedup(
                    file_path=tmp_path, filename="optics_figs.pdf", user=self.teacher_a
                )

            with patch(
                "content_ingestion.storage.drive_client.GoogleDriveClient.is_configured",
                True,
            ), patch(
                "content_ingestion.storage.drive_client.GoogleDriveClient.upload_bytes",
                autospec=True,
                side_effect=_fake_drive_upload,
            ):
                from content_ingestion.canonical_service import update_canonical_diagrams_from_paper
                all_uploaded = PdfInspectionService.upload_all_figures_to_drive(
                    summary1["inspection_id"], "Optics Figs"
                )
                update_canonical_diagrams_from_paper(cdoc.id, all_uploaded)

            self.assertEqual(len(all_uploaded), 3)
            cdoc.refresh_from_db()
            self.assertEqual(len(cdoc.diagrams_json), 3)
            for d in cdoc.diagrams_json:
                self.assertTrue(d["drive_file_id"].startswith("drv_id_"))
                self.assertEqual(d["thumbnail_b64"], thumb_b64)

            # Teacher 1 creates Paper selecting ONLY fig_all_2 -> Paper gets ONLY fig_all_2
            self.client.force_authenticate(user=self.teacher_a)
            res_p1 = self.client.post(
                "/api/papers/",
                {
                    "title": "Teacher 1 Paper",
                    "subjects": ["Physics"],
                    "total_question_count": 3,
                    "specifications": {
                        "source_mode": "pdf",
                        "inspection_id": summary1["inspection_id"],
                        "selected_figure_ids": ["fig_all_2"],
                    },
                },
                format="json",
            )
            self.assertEqual(res_p1.status_code, 201)
            paper1 = Paper.objects.get(pk=res_p1.data["id"])
            p1_attached_ids = [d["figure_id"] for d in paper1.specifications["attached_diagrams"]]
            self.assertEqual(p1_attached_ids, ["fig_all_2"])

            # Clear ephemeral cache/scratch completely and let Teacher 2 upload the same PDF
            PdfInspectionService._inspection_cache.pop(summary1["inspection_id"], None)
            self.client.force_authenticate(user=self.teacher_b)
            res_insp2 = self.client.post(
                "/api/papers/inspect-pdf/",
                {"file": SimpleUploadedFile("teacher2_optics.pdf", pdf_bytes, content_type="application/pdf")},
                format="multipart",
            )
            self.assertEqual(res_insp2.status_code, 200)
            # Teacher 2 sees ALL 3 diagrams (fig_all_1, fig_all_2, fig_all_3), not just fig_all_2!
            t2_fig_ids = sorted(f["figure_id"] for f in res_insp2.data["figures"])
            self.assertEqual(t2_fig_ids, ["fig_all_1", "fig_all_2", "fig_all_3"])
            for f in res_insp2.data["figures"]:
                self.assertEqual(f["thumbnail_b64"], thumb_b64)
                self.assertTrue(f["drive_file_id"].startswith("drv_id_"))

            # Teacher 2 creates Paper selecting ONLY fig_all_3 -> Paper 2 uses ONLY fig_all_3
            res_p2 = self.client.post(
                "/api/papers/",
                {
                    "title": "Teacher 2 Paper",
                    "subjects": ["Physics"],
                    "total_question_count": 3,
                    "specifications": {
                        "source_mode": "pdf",
                        "inspection_id": res_insp2.data["inspection_id"],
                        "selected_figure_ids": ["fig_all_3"],
                    },
                },
                format="json",
            )
            self.assertEqual(res_p2.status_code, 201)
            paper2 = Paper.objects.get(pk=res_p2.data["id"])
            p2_attached_ids = [d["figure_id"] for d in paper2.specifications["attached_diagrams"]]
            self.assertEqual(p2_attached_ids, ["fig_all_3"])
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)






