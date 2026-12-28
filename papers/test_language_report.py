from django.test import TestCase
from rest_framework.test import APIClient

from papers.models import Paper
from papers.views import _persist_paper_output_language
from schools.models import School
from users.models import User


class PaperLanguageReportApiTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="Lang Test School")
        self.teacher = User.objects.create_user(
            username="lang_teacher",
            password="pw",
            school=self.school,
            role="Teacher",
        )
        from users.capability_defaults import grant_teacher_defaults

        grant_teacher_defaults(self.teacher)
        self.client = APIClient()
        self.client.force_authenticate(user=self.teacher)

    def test_pdf_paper_language_report_endpoint_and_persist(self):
        gu_text = "શ્રેણિક ગુણાકાર માટે પાયાની શરતનું પાલન થવું જરૂરી છે અને તેની કક્ષા શોધો. " * 6
        en_text = "Calculate the product of two matrices and state its order. " * 2
        paper = Paper.objects.create(
            title="Gujarati Matrices Paper",
            created_by=self.teacher,
            school=self.school,
            specifications={
                "source_mode": "pdf",
                "pdf_filename": "matrices_gujarati.pdf",
                "extracted_text": gu_text + en_text,
            },
        )

        res = self.client.get(f"/api/papers/{paper.id}/language-report/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["output_language"], "gu")
        report = res.data["language_report"]
        self.assertEqual(report["default_language"], "gu")
        codes = [o["code"] for o in report["selectable_options"]]
        self.assertIn("gu", codes)
        self.assertIn("en", codes)

        # Persist teacher override
        saved_code = _persist_paper_output_language(paper, "Gujarati")
        self.assertEqual(saved_code, "gu")
        paper.refresh_from_db()
        self.assertEqual(paper.specifications["output_language"], "gu")

    def test_stored_language_report_reused_without_rescan(self):
        cached_report = {
            "breakdown": [
                {"code": "ur", "label": "Urdu", "native_label": "اردو", "script": "arabic", "percent": 80.0, "confident": True},
                {"code": "en", "label": "English", "native_label": "English", "script": "latin", "percent": 20.0, "confident": True},
            ],
            "default_language": "ur",
            "ambiguous_groups": [],
            "selectable_options": [
                {"code": "ur", "label": "Urdu", "native_label": "اردو", "percent": 80.0, "reason": "most_content", "rtl": True},
                {"code": "en", "label": "English", "native_label": "English", "percent": 20.0, "reason": "detected", "rtl": False},
            ],
            "non_primary_percent": 20.0,
            "translation_heavy": False,
            "translation_threshold": 25.0,
            "total_letters_analyzed": 500,
        }
        paper = Paper.objects.create(
            title="Urdu History Paper",
            created_by=self.teacher,
            school=self.school,
            specifications={
                "source_mode": "pdf",
                "output_language": "ur",
                "language_report": cached_report,
            },
        )
        res = self.client.get(f"/api/papers/{paper.id}/language-report/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["output_language"], "ur")
        self.assertEqual(res.data["language_report"]["default_language"], "ur")
