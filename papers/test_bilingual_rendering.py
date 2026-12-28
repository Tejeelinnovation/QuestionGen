from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from attempts.models import Answer, Attempt
from attempts.scorecard_pdf import StudentScorecardPdfService, build_attempt_scorecard_pdf
from attempts.serializers import (
    AttemptStartResponseSerializer,
    StudentAttemptResultSerializer,
    TeacherAttemptResultSerializer,
)
from papers.docx_export import ExamPaperDocxService
from papers.models import Delivery, Paper, PaperVersion
from papers.pdf_export import ExamPaperPdfService
from papers.publishing import PaperPublishingService
from schools.models import School
from users.models import User


class BilingualPublishingAndExportTests(SimpleTestCase):
    def _make_version(self, lang: str, q_stem: str, q_stem_en: str, opt_a: str, opt_a_en: str, ans: str, ans_en: str):
        school = SimpleNamespace(name="Greenwood High School")
        paper = SimpleNamespace(
            id=1,
            title="Mathematics Exam Paper",
            school=school,
            instructions="Attempt all questions.",
            duration_minutes=60,
            subjects=["Mathematics"],
            specifications={"output_language": lang},
        )
        version = SimpleNamespace(
            id=10,
            paper=paper,
            version_label="A",
            proficiency_tier=None,
            proficiency_label="",
            variant_index=1,
            total_marks=3,
            constraints_used={"output_language": lang},
            question_snapshot=[
                {
                    "question_id": 101,
                    "question_type": "MCQ",
                    "marks": 1,
                    "question_text": q_stem,
                    "question_text_en": q_stem_en,
                    "options": {"A": opt_a, "B": "0"},
                    "options_en": {"A": opt_a_en, "B": "0"},
                    "correct_answer": "A",
                    "correct_answer_en": opt_a_en,
                },
                {
                    "question_id": 102,
                    "question_type": "SHORT_ANSWER",
                    "marks": 2,
                    "question_text": q_stem,
                    "question_text_en": q_stem_en,
                    "correct_answer": ans,
                    "correct_answer_en": ans_en,
                },
            ],
        )
        return version

    def test_publishing_includes_bilingual_fields_and_headers(self):
        v = self._make_version(
            "gu",
            "સમીકરણ $x^2 - 4 = 0$ ઉકેલો.",
            "Solve the equation $x^2 - 4 = 0$.",
            "બે ઉકેલ",
            "Two solutions",
            "મૂળ $\\pm 2$ છે.",
            "The roots are $\\pm 2$.",
        )
        svc = PaperPublishingService()
        student_payload = svc.generate_student_exam_paper(v)
        self.assertEqual(student_payload["output_language"], "gu")
        self.assertTrue(student_payload["header_labels"]["bilingual"])
        self.assertEqual(student_payload["sections"][0]["questions"][0]["question_text_en"], "Solve the equation $x^2 - 4 = 0$.")
        self.assertEqual(student_payload["sections"][0]["questions"][0]["options_en"]["A"], "Two solutions")
        self.assertNotIn("correct_answer_en", student_payload["sections"][0]["questions"][0])

        teacher_payload = svc.generate_teacher_answer_key(v)
        self.assertEqual(teacher_payload["output_language"], "gu")
        all_teacher_qs = [q for sec in teacher_payload["sections"] for q in sec["questions"]]
        self.assertEqual(all_teacher_qs[1]["correct_answer_en"], "The roots are $\\pm 2$.")

    def test_gujarati_pdf_and_docx_render_bilingual_content(self):
        v = self._make_version(
            "gu",
            "સમીકરણ $x^2 - 4 = 0$ ઉકેલો.",
            "Solve the equation $x^2 - 4 = 0$.",
            "બે ઉકેલ",
            "Two solutions",
            "મૂળ $\\pm 2$ છે.",
            "The roots are $\\pm 2$.",
        )
        pdf_svc = ExamPaperPdfService()
        _, html_student = pdf_svc._build_full_html(v, is_answer_key=False)
        self.assertIn("Solve the equation", html_student)
        self.assertIn("Two solutions", html_student)
        self.assertIn("વિભાગ A", html_student)

        _, html_key = pdf_svc._build_full_html(v, is_answer_key=True)
        self.assertIn("The roots are", html_key)

        pdf_buf = pdf_svc.generate_student_paper(v)
        self.assertTrue(pdf_buf.getvalue().startswith(b"%PDF-"))

        docx_svc = ExamPaperDocxService()
        docx_buf = docx_svc.generate_student_paper(v)
        self.assertGreater(len(docx_buf.getvalue()), 1000)

        import docx as python_docx

        student_doc = python_docx.Document(docx_buf)
        all_text = "\n".join(p.text for p in student_doc.paragraphs)
        for tbl in student_doc.tables:
            for row in tbl.rows:
                for cell in row.cells:
                    all_text += "\n" + cell.text
        self.assertIn("Solve the equation", all_text)
        self.assertIn("Two solutions", all_text)
        self.assertIn("વિભાગ A", all_text)

    def test_urdu_rtl_pdf_and_docx_render_bilingual_content(self):
        v = self._make_version(
            "ur",
            "مساوات $x^2 - 4 = 0$ حل کریں۔",
            "Solve the equation $x^2 - 4 = 0$.",
            "دو حل",
            "Two solutions",
            "جڑیں $\\pm 2$ ہیں۔",
            "The roots are $\\pm 2$.",
        )
        pdf_svc = ExamPaperPdfService()
        _, html_student = pdf_svc._build_full_html(v, is_answer_key=False)
        self.assertIn('class="q-stem-cell rtl"', html_student)
        self.assertIn("direction:ltr;text-align:left;", html_student)
        self.assertIn("Solve the equation", html_student)
        self.assertIn("Two solutions", html_student)

        pdf_buf = pdf_svc.generate_student_paper(v)
        self.assertTrue(pdf_buf.getvalue().startswith(b"%PDF-"))

        docx_buf = ExamPaperDocxService().generate_student_paper(v)
        self.assertGreater(len(docx_buf.getvalue()), 1000)

    def test_english_only_paper_does_not_duplicate_headers(self):
        v = self._make_version(
            "en",
            "Solve $x^2 - 4 = 0$.",
            "Solve $x^2 - 4 = 0$.",
            "Two",
            "Two",
            "$\\pm 2$",
            "$\\pm 2$",
        )
        pdf_svc = ExamPaperPdfService()
        _, html_student = pdf_svc._build_full_html(v, is_answer_key=False)
        # Two questions in fixture, each should appear exactly once (no English companion duplicate)
        self.assertEqual(html_student.count("Solve "), 2)
        self.assertNotIn(" / ", html_student.split('class="section-title">')[1].split("</td>")[0])


class BilingualAttemptSerializerAndScorecardTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="Bilingual Test School")
        self.teacher = User.objects.create_user(
            username="bi_teacher", password="pw", role="Teacher", school=self.school
        )
        self.student = User.objects.create_user(
            username="bi_student", password="pw", role="Student", school=self.school
        )
        self.paper = Paper.objects.create(
            title="Gujarati Physics",
            created_by=self.teacher,
            school=self.school,
            specifications={"output_language": "gu"},
        )
        self.version = PaperVersion.objects.create(
            paper=self.paper,
            version_label="A",
            total_marks=2,
            status="FINALIZED",
            constraints_used={"output_language": "gu"},
            question_snapshot=[
                {
                    "question_id": 1,
                    "question_type": "MCQ",
                    "marks": 2,
                    "question_text": "વેગનો SI એકમ કયો છે?",
                    "question_text_en": "What is the SI unit of velocity?",
                    "options": {"A": "મી/સે", "B": "કિગ્રા"},
                    "options_en": {"A": "m/s", "B": "kg"},
                    "correct_answer": "A",
                    "correct_answer_en": "m/s",
                    "language_meta": {"primary_language": "gu", "english_companion_present": True},
                }
            ],
        )
        self.delivery = Delivery.objects.create(
            paper_version=self.version,
            created_by=self.teacher,
            mode="ONLINE",
            status="PUBLISHED",
        )
        self.attempt = Attempt.objects.create(
            delivery=self.delivery,
            student=self.student,
            status="EVALUATED",
            score=2,
            max_score=2,
        )
        Answer.objects.create(
            attempt=self.attempt,
            question_id=1,
            question_snapshot=self.version.question_snapshot[0],
            student_response="A",
            is_correct=True,
            marks_awarded=2,
        )

    def test_attempt_serializers_expose_bilingual_fields(self):
        teacher_data = TeacherAttemptResultSerializer(self.attempt).data
        a0 = teacher_data["answers"][0]
        self.assertEqual(a0["question_text_en"], "What is the SI unit of velocity?")
        self.assertEqual(a0["correct_answer_en"], "m/s")

        student_data = StudentAttemptResultSerializer(self.attempt).data
        sa0 = student_data["answers"][0]
        self.assertEqual(sa0["question_text_en"], "What is the SI unit of velocity?")
        self.assertEqual(sa0["options_en"]["A"], "m/s")

    def test_scorecard_pdf_uses_exam_medium_and_bilingual_text(self):
        svc = StudentScorecardPdfService(self.attempt)
        cand_html = svc._build_candidate_grid_html()
        marks_html = svc._build_marks_table_html()
        self.assertIn("GUJARATI", cand_html.upper())
        self.assertIn("What is the SI unit of velocity?", marks_html)
        pdf_bytes = build_attempt_scorecard_pdf(self.attempt)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
