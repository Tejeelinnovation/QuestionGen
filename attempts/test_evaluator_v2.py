from __future__ import annotations

from decimal import Decimal
from django.test import SimpleTestCase

from attempts.evaluator import ExamEvaluationEngine, check_math_equivalence, round_to_quarter


class PrecisionEvaluatorV2Tests(SimpleTestCase):
    def setUp(self):
        self.engine = ExamEvaluationEngine()

    def test_round_to_quarter(self):
        self.assertEqual(round_to_quarter(1.13), Decimal("1.25"))
        self.assertEqual(round_to_quarter(1.12), Decimal("1.00"))
        self.assertEqual(round_to_quarter(2.6), Decimal("2.50"))
        self.assertEqual(round_to_quarter(3.88, max_val=Decimal("4.00")), Decimal("4.00"))

    def test_msq_exact_and_partial_credit(self):
        q = {"question_type": "MSQ", "marks": 4, "correct_answer": "A, C"}
        # Exact match -> full 4.00
        exact = self.engine.evaluate_answer(q, "C, A")
        self.assertTrue(exact.is_correct)
        self.assertEqual(exact.marks_awarded, Decimal("4.00"))
        # 1 of 2 correct -> 2.00
        partial = self.engine.evaluate_answer(q, "A")
        self.assertFalse(partial.is_correct)
        self.assertEqual(partial.marks_awarded, Decimal("2.00"))
        # Guessing all options penalized -> 0.00
        guess = self.engine.evaluate_answer(q, "A, B, C, D")
        self.assertEqual(guess.marks_awarded, Decimal("0.00"))

    def test_true_false_variants(self):
        q = {"question_type": "TRUE_FALSE", "marks": 1, "correct_answer": "True"}
        self.assertTrue(self.engine.evaluate_answer(q, "true").is_correct)
        self.assertTrue(self.engine.evaluate_answer(q, "T").is_correct)
        self.assertFalse(self.engine.evaluate_answer(q, "False").is_correct)

    def test_match_the_following_partial_credit(self):
        q = {
            "question_type": "MATCH_THE_FOLLOWING",
            "marks": 4,
            "correct_answer": "1-A, 2-B, 3-C, 4-D",
        }
        res = self.engine.evaluate_answer(q, "1-A, 2-B, 3-D, 4-C")
        self.assertFalse(res.is_correct)
        self.assertEqual(res.marks_awarded, Decimal("2.00"))
        full = self.engine.evaluate_answer(q, '{"1": "A", "2": "B", "3": "C", "4": "D"}')
        self.assertTrue(full.is_correct)
        self.assertEqual(full.marks_awarded, Decimal("4.00"))

    def test_numerical_unit_conversion(self):
        q = {"question_type": "NUMERICAL", "marks": 2, "correct_answer": "1 m"}
        res = self.engine.evaluate_answer(q, "100 cm")
        self.assertTrue(res.is_correct)
        self.assertEqual(res.marks_awarded, Decimal("2.00"))
        self.assertEqual(res.matched_rule, "NUMERICAL_UNIT")

        wrong = self.engine.evaluate_answer(q, "12 cm")
        self.assertFalse(wrong.is_correct)
        self.assertEqual(wrong.marks_awarded, Decimal("0.00"))

    def test_fuzzy_one_word_and_fill_blank(self):
        q = {"question_type": "ONE_WORD", "marks": 1, "correct_answer": "Photosynthesis"}
        res = self.engine.evaluate_answer(q, "photosynthesiz")
        self.assertTrue(res.is_correct)
        self.assertEqual(res.marks_awarded, Decimal("1.00"))
        self.assertEqual(res.matched_rule, "FUZZY_TEXT")
        self.assertGreaterEqual(res.confidence, 0.88)

    def test_safe_symbolic_math_equivalence(self):
        self.assertTrue(check_math_equivalence("2(x+1)", "2x+2"))
        self.assertTrue(check_math_equivalence(r"\frac{1}{2}", "0.5"))
        self.assertTrue(check_math_equivalence("(x+1)^2", "x² + 2x + 1"))
        self.assertFalse(check_math_equivalence("2x+1", "2x+3"))

        q = {"question_type": "SHORT_ANSWER", "marks": 3, "correct_answer": r"\frac{x+1}{2}"}
        res = self.engine.evaluate_answer(q, "0.5x + 0.5")
        self.assertTrue(res.is_correct)
        self.assertEqual(res.marks_awarded, Decimal("3.00"))
        self.assertEqual(res.grading_source, "AUTO_MATH")
