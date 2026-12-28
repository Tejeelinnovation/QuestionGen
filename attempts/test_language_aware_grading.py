from __future__ import annotations

import json
from decimal import Decimal
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from attempts.ai_grader import (
    _feedback_language_label,
    process_grading_job,
)
from attempts.evaluator import ExamEvaluationEngine
from attempts.models import (
    Answer,
    AnswerGradeCache,
    Attempt,
    AttemptStatus,
    AutoGradingJob,
    GradingJobStatus,
    GradingSource,
)
from papers.models import Delivery, DeliveryMode, DeliveryStatus, Paper, PaperVersion, VersionStatus
from schools.models import ClassSection, School
from users.capability_defaults import grant_student_defaults, grant_teacher_defaults
from users.models import User


class LanguageAwareDeterministicEvaluatorTests(SimpleTestCase):
    def setUp(self):
        self.ev = ExamEvaluationEngine()

    def test_regional_numerals_match_ascii_equivalents(self):
        # Gujarati numerals ૫૦% == 50%
        res_gu = self.ev.evaluate_answer(
            {"question_type": "NUMERICAL", "marks": 2, "correct_answer": "50%"},
            "૫૦%",
        )
        self.assertTrue(res_gu.is_correct)
        self.assertEqual(res_gu.marks_awarded, Decimal("2.00"))

        # Devanagari numeral ४ == 4
        res_hi = self.ev.evaluate_answer(
            {"question_type": "NUMERICAL", "marks": 1, "correct_answer": "4"},
            "४",
        )
        self.assertTrue(res_hi.is_correct)
        self.assertEqual(res_hi.marks_awarded, Decimal("1.00"))

        # Extended Arabic-Indic (Urdu) ۱۲ == 12
        res_ur = self.ev.evaluate_answer(
            {"question_type": "SHORT_ANSWER", "marks": 1, "correct_answer": "12"},
            "۱۲",
        )
        self.assertTrue(res_ur.is_correct)
        self.assertEqual(res_ur.marks_awarded, Decimal("1.00"))

    def test_bilingual_english_companion_fallback(self):
        snap = {
            "question_type": "ONE_WORD",
            "marks": 1,
            "correct_answer": "મિટોકોન્ડ્રિયા",
            "correct_answer_en": "Mitochondria",
        }
        # Primary Gujarati matches
        r1 = self.ev.evaluate_answer(snap, "મિટોકોન્ડ્રિયા")
        self.assertTrue(r1.is_correct)
        # English companion matches
        r2 = self.ev.evaluate_answer(snap, "mitochondria")
        self.assertTrue(r2.is_correct)

        # Unit-aware bilingual numeric answer
        num_snap = {
            "question_type": "NUMERICAL",
            "marks": 2,
            "correct_answer": "10 મી",
            "correct_answer_en": "10 m",
        }
        r3 = self.ev.evaluate_answer(num_snap, "1000 cm")
        self.assertTrue(r3.is_correct)
        self.assertEqual(r3.marks_awarded, Decimal("2.00"))

    def test_indic_combining_marks_are_preserved(self):
        # કામ ("work") vs કમ ("less") differ only by vowel matra 'ા' (category Mc)
        snap = {
            "question_type": "ONE_WORD",
            "marks": 1,
            "correct_answer": "કામ",
        }
        res_exact = self.ev.evaluate_answer(snap, "કામ")
        self.assertTrue(res_exact.is_correct)

        res_wrong = self.ev.evaluate_answer(snap, "કમ")
        self.assertIsNone(res_wrong.is_correct)  # Must NOT match exact canonical text


class LanguageAwareAIGraderPipelineTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="Polyglot Academy")
        self.teacher = User.objects.create_user(
            username="t_poly", password="pw", school=self.school, role="Teacher", primary_subject="Biology"
        )
        grant_teacher_defaults(self.teacher)
        self.cls = ClassSection.objects.create(
            school=self.school, standard=10, section="B", class_teacher=self.teacher
        )
        self.student = User.objects.create_user(
            username="s_poly", password="pw", school=self.school, role="Student", class_section=self.cls
        )
        grant_student_defaults(self.student)

        self.paper = Paper.objects.create(
            title="Biology Bilingual Paper",
            created_by=self.teacher,
            school=self.school,
            subjects=["Biology"],
            specifications={"output_language": "gu"},
        )
        self.version = PaperVersion.objects.create(
            paper=self.paper,
            version_label="A",
            total_marks=Decimal("12.00"),
            status=VersionStatus.FINALIZED,
            constraints_used={"output_language": "gu"},
            question_snapshot=[
                {
                    "question_id": 201,
                    "question_text": "પ્રકાશસંશ્લેષણ સમજાવો.",
                    "question_text_en": "Explain photosynthesis.",
                    "question_type": "LONG_ANSWER",
                    "marks": 3,
                    "correct_answer": "વનસ્પતિ સૂર્યપ્રકાશ, પાણી અને CO2 વડે ખોરાક બનાવે છે.",
                    "correct_answer_en": "Plants use sunlight, water, and CO2 to make food.",
                },
                {
                    "question_id": 202,
                    "question_text": "શ્વસન એટલે શું?",
                    "question_text_en": "What is respiration?",
                    "question_type": "SHORT_ANSWER",
                    "marks": 3,
                    "correct_answer": "ઓક્સિજનની મદદથી ખોરાકમાંથી ઊર્જા મેળવવી.",
                    "correct_answer_en": "Breaking down food using oxygen to release energy.",
                },
                {
                    "question_id": 203,
                    "question_text": "હૃદયનું કાર્ય જણાવો.",
                    "question_text_en": "State the function of the heart.",
                    "question_type": "SHORT_ANSWER",
                    "marks": 3,
                    "correct_answer": "લોહીનું પરિભ્રમણ કરવું.",
                    "correct_answer_en": "Pump and circulate blood throughout the body.",
                },
                {
                    "question_id": 204,
                    "question_text": "બેક્ટેરિયાનું ઉદાહરણ આપો.",
                    "question_text_en": "Give an example of bacteria.",
                    "question_type": "SHORT_ANSWER",
                    "marks": 3,
                    "correct_answer": "લેક્ટોબેસિલસ",
                    "correct_answer_en": "Lactobacillus",
                },
            ],
        )
        self.delivery = Delivery.objects.create(
            paper_version=self.version,
            mode=DeliveryMode.ONLINE,
            status=DeliveryStatus.ACTIVE,
            created_by=self.teacher,
            target_class=self.cls,
        )
        self.delivery.assigned_students.add(self.student)
        self.attempt = Attempt.objects.create(
            delivery=self.delivery,
            student=self.student,
            status=AttemptStatus.SUBMITTED,
            score=Decimal("0.00"),
            max_score=Decimal("12.00"),
            submitted_at=timezone.now(),
        )
        self.ans_gu = Answer.objects.create(
            attempt=self.attempt,
            question_id=201,
            question_snapshot=self.version.question_snapshot[0],
            student_response="લીલા છોડ સૂર્યપ્રકાશ અને પાણીનો ઉપયોગ કરીને પોતાનો ખોરાક બનાવે છે.",
            grading_source=GradingSource.AI_QUEUED,
        )
        self.ans_en = Answer.objects.create(
            attempt=self.attempt,
            question_id=202,
            question_snapshot=self.version.question_snapshot[1],
            student_response="Cells break down glucose with oxygen to release energy.",
            grading_source=GradingSource.AI_QUEUED,
        )
        self.ans_hinglish = Answer.objects.create(
            attempt=self.attempt,
            question_id=203,
            question_snapshot=self.version.question_snapshot[2],
            student_response="Dil ka kaam hota hai ki woh blood ko pure body mein pump karta hai.",
            grading_source=GradingSource.AI_QUEUED,
        )
        self.ans_ur = Answer.objects.create(
            attempt=self.attempt,
            question_id=204,
            question_snapshot=self.version.question_snapshot[3],
            student_response="لیکٹوبیسلس بیکٹیریا کی ایک مثال ہے۔",
            grading_source=GradingSource.AI_QUEUED,
        )

    def test_mixed_language_batch_detects_each_answer_and_requests_matching_feedback(self):
        captured_prompts = []

        def _fake_llm(prompt: str):
            captured_prompts.append(prompt)
            return (
                {
                    "results": [
                        {
                            "answer_id": self.ans_gu.id,
                            "detected_language": "gu",
                            "criteria": [{"label": "Concept", "points": 2.5, "max_points": 3, "status": "partial", "evidence_quote": "સૂર્યપ્રકાશ"}],
                            "total_marks": 2.5,
                            "confidence": 0.90,
                            "feedback": "સરસ જવાબ! CO2 નો ઉલ્લેખ કરો તો પૂરા ગુણ મળશે.",
                        },
                        {
                            "answer_id": self.ans_en.id,
                            "detected_language": "en",
                            "criteria": [{"label": "Concept", "points": 3.0, "max_points": 3, "status": "met", "evidence_quote": "oxygen to release energy"}],
                            "total_marks": 3.0,
                            "confidence": 0.92,
                            "feedback": "Clear and accurate explanation.",
                        },
                        {
                            "answer_id": self.ans_hinglish.id,
                            "detected_language": "hinglish",
                            "criteria": [{"label": "Concept", "points": 3.0, "max_points": 3, "status": "met", "evidence_quote": "blood ko pure body mein pump"}],
                            "total_marks": 3.0,
                            "confidence": 0.86,
                            "feedback": "Bahut achha jawab! Sahi concept explain kiya hai.",
                        },
                        {
                            "answer_id": self.ans_ur.id,
                            "detected_language": "ur",
                            "criteria": [{"label": "Concept", "points": 3.0, "max_points": 3, "status": "met", "evidence_quote": "لیکٹوبیسلس"}],
                            "total_marks": 3.0,
                            "confidence": 0.88,
                            "feedback": "بالکل درست مثال دی ہے۔",
                        },
                    ]
                },
                "gemini",
            )

        job = AutoGradingJob.objects.create(attempt=self.attempt, status=GradingJobStatus.QUEUED)
        with patch("attempts.ai_grader._call_llm_with_failover", side_effect=_fake_llm):
            done = process_grading_job(job.id)

        self.assertEqual(done.status, GradingJobStatus.COMPLETED)
        self.assertEqual(len(captured_prompts), 1)
        prompt = captured_prompts[0]

        # Extract embedded JSON payload to assert exact per-answer fields
        json_str = prompt.split("QUESTIONS AND STUDENT ANSWERS:\n", 1)[1]
        items = {item["answer_id"]: item for item in json.loads(json_str)}

        self.assertEqual(items[self.ans_gu.id]["exam_language"], "gu")
        self.assertEqual(items[self.ans_gu.id]["student_answer_language"], "gu")
        self.assertIn("Gujarati", items[self.ans_gu.id]["feedback_language_instruction"])
        self.assertEqual(items[self.ans_gu.id]["question_text_en"], "Explain photosynthesis.")
        self.assertEqual(items[self.ans_gu.id]["reference_answer_en"], "Plants use sunlight, water, and CO2 to make food.")

        self.assertEqual(items[self.ans_en.id]["student_answer_language"], "en")
        self.assertEqual(items[self.ans_en.id]["feedback_language_instruction"], "English")

        self.assertEqual(items[self.ans_hinglish.id]["student_answer_language"], "hinglish")
        self.assertIn("Hinglish", items[self.ans_hinglish.id]["feedback_language_instruction"])

        self.assertIn(items[self.ans_ur.id]["student_answer_language"], ("ur", "ar", "fa"))
        self.assertIn("feedback_language_instruction", items[self.ans_ur.id])

        # Verify feedback stored per answer in matching language
        self.ans_gu.refresh_from_db()
        self.ans_en.refresh_from_db()
        self.ans_hinglish.refresh_from_db()
        self.ans_ur.refresh_from_db()
        self.attempt.refresh_from_db()

        self.assertIn("સરસ જવાબ", self.ans_gu.ai_feedback)
        self.assertEqual(self.ans_en.ai_feedback, "Clear and accurate explanation.")
        self.assertIn("Bahut achha", self.ans_hinglish.ai_feedback)
        self.assertIn("درست", self.ans_ur.ai_feedback)
        self.assertEqual(self.attempt.score, Decimal("11.50"))
        self.assertEqual(self.attempt.status, AttemptStatus.EVALUATED)
        self.assertEqual(AnswerGradeCache.objects.count(), 4)

    def test_feedback_language_label_helper(self):
        self.assertIn("Hinglish", _feedback_language_label("hinglish"))
        self.assertIn("Gujlish", _feedback_language_label("gujlish"))
        self.assertIn("ગુજરાતી", _feedback_language_label("gu"))
        self.assertEqual(_feedback_language_label("en"), "English")
