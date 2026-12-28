import json
from unittest.mock import patch

from django.test import SimpleTestCase

from generation.services.llm_generation import LLMQuestionGenerationService
from generation.services.tier_variant_engine import ParaphraseAndInversionService


class BilingualGenerationPhase3Tests(SimpleTestCase):
    def test_language_directive_gujarati_urdu_and_english(self):
        gu_dir = LLMQuestionGenerationService._build_language_directive("gu")
        self.assertIn("GUJARATI", gu_dir)
        self.assertIn("question_text_en", gu_dir)
        self.assertIn("ZERO English prose", gu_dir)

        ur_dir = LLMQuestionGenerationService._build_language_directive("ur")
        self.assertIn("URDU", ur_dir)
        self.assertIn("right-to-left", ur_dir)

        en_dir = LLMQuestionGenerationService._build_language_directive("en")
        self.assertIn("ENGLISH ONLY", en_dir)

    def test_translate_source_chunk_skips_matching_and_translates_other(self):
        svc = LLMQuestionGenerationService(api_key="fake-key")
        gu_text = "શ્રેણિક ગુણાકાર માટે પાયાની શરતનું પાલન થવું જરૂરી છે અને તેની કક્ષા શોધો. " * 3
        with patch.object(svc, "_call_llm_provider") as mock_call:
            out = svc._translate_source_chunk_if_needed(gu_text, "gu")
            self.assertEqual(out, gu_text)
            mock_call.assert_not_called()

        en_text = (
            "Calculate the product of matrices $A$ and $B$ and determine whether "
            "matrix multiplication satisfies the commutative property in general."
        )
        translated_mock = "શ્રેણિક $A$ અને $B$ નો ગુણાકાર શોધો અને નક્કી કરો કે ગુણાકાર ક્રમના નિયમનું પાલન કરે છે કે નહીં."
        with patch.object(svc, "_call_llm_provider", return_value=translated_mock) as mock_call:
            out = svc._translate_source_chunk_if_needed(en_text, "gu")
            self.assertEqual(out, translated_mock)
            mock_call.assert_called_once()

    def test_parse_llm_response_preserves_bilingual_fields(self):
        svc = LLMQuestionGenerationService(api_key="fake-key")
        payload = [
            {
                "question_text": r"જો શ્રેણિક $A$ ની કક્ષા $m \times n$ હોય, તો તેનો અર્થ શું?",
                "question_text_en": r"If matrix $A$ has order $m \times n$, what does it mean?",
                "question_type": "MCQ",
                "marks": 1,
                "options": {"A": "m હાર, n સ્તંભ", "B": "n હાર, m સ્તંભ", "C": "m+n હાર", "D": "m-n સ્તંભ"},
                "options_en": {"A": "m rows, n columns", "B": "n rows, m columns", "C": "m+n rows", "D": "m-n columns"},
                "correct_answer": "A",
                "correct_answer_en": "A",
            }
        ]
        drafts = svc._parse_llm_response(json.dumps(payload, ensure_ascii=False), 1, {"output_language": "gu"})
        self.assertEqual(len(drafts), 1)
        d = drafts[0]
        self.assertIn("m rows", d.options_en["A"])
        self.assertTrue(d.language_meta["bilingual"])
        self.assertEqual(d.language_meta["primary_language"], "gu")

    def test_repair_language_drift_fixes_only_english_leaked_question(self):
        svc = LLMQuestionGenerationService(api_key="fake-key")
        payload = [
            {
                "question_text": "શ્રેણિક ગુણાકાર માટે કઈ પાયાની શરતનું પાલન થવું જરૂરી છે?",
                "question_text_en": "What basic condition must hold for matrix multiplication?",
                "question_type": "SHORT_ANSWER",
                "marks": 2,
                "correct_answer": "પ્રથમ શ્રેણિકના સ્તંભ અને બીજા શ્રેણિકની હાર સરખા હોવા જોઈએ.",
                "correct_answer_en": "Columns of the first matrix must equal rows of the second.",
            },
            {
                # Exact Matrices PDF drift bug (English leaked into primary Gujarati field)
                "question_text": "Does matrix multiplication follow the commutative law whenever both products are defined?",
                "question_text_en": "Does matrix multiplication follow the commutative law whenever both products are defined?",
                "question_type": "SHORT_ANSWER",
                "marks": 3,
                "correct_answer": "No, matrix multiplication is not commutative in general.",
                "correct_answer_en": "No, matrix multiplication is not commutative in general.",
            },
        ]
        drafts = svc._parse_llm_response(json.dumps(payload, ensure_ascii=False), 1, {"output_language": "gu"})

        repaired_resp = json.dumps(
            [
                {
                    "index": 1,
                    "question_text": "જ્યારે બંને ગુણાકાર શક્ય હોય ત્યારે શું શ્રેણિક ગુણાકાર ક્રમના નિયમનું પાલન કરે છે?",
                    "question_text_en": "Does matrix multiplication follow the commutative law whenever both products are defined?",
                    "options": None,
                    "options_en": None,
                    "correct_answer": "ના, સામાન્ય રીતે શ્રેણિક ગુણાકાર ક્રમના નિયમનું પાલન કરતો નથી.",
                    "correct_answer_en": "No, matrix multiplication is not commutative in general.",
                }
            ],
            ensure_ascii=False,
        )

        with patch.object(svc, "_call_llm_provider", return_value=repaired_resp) as mock_call:
            fixed = svc._repair_language_drift_batch(drafts, "gu")
            mock_call.assert_called_once()
            # Ensure ONLY index 1 (the drifted question) was sent for repair!
            sent_prompt = mock_call.call_args[0][0]
            self.assertNotIn("પાયાની શરત", sent_prompt)
            self.assertIn("commutative law", sent_prompt)

        self.assertIn("ક્રમના નિયમ", fixed[1].question_text)
        self.assertFalse(fixed[1].metadata.get("needs_language_review"))

    def test_tier_variant_validator_preserves_bilingual_fields(self):
        base_q = {
            "question_type": "MCQ",
            "marks": 1,
            "question_text": "શ્રેણિકની કક્ષા શું છે?",
            "question_text_en": "What is the order of the matrix?",
            "options": {"A": "૨ × ૨", "B": "૩ × ૩", "C": "૨ × ૩", "D": "૩ × ૨"},
            "options_en": {"A": "2 x 2", "B": "3 x 3", "C": "2 x 3", "D": "3 x 2"},
            "correct_answer": "A",
            "correct_answer_en": "A",
            "language_meta": {"primary_language": "gu", "primary_label": "Gujarati", "bilingual": True},
        }
        raw_v = {
            "question_text": "આપેલ શ્રેણિકની કક્ષા જણાવો.",
            "question_text_en": "State the order of the given matrix.",
            "options": {"A": "૨ × ૨", "B": "૩ × ૩", "C": "૨ × ૩", "D": "૩ × ૨"},
            "options_en": {"A": "2 x 2", "B": "3 x 3", "C": "2 x 3", "D": "3 x 2"},
            "correct_answer": "A",
            "correct_answer_en": "A",
        }
        out = ParaphraseAndInversionService._validate_ai_variant(base_q, raw_v)
        self.assertIsNotNone(out)
        self.assertEqual(out["question_text_en"], "State the order of the given matrix.")
        self.assertEqual(out["options_en"]["B"], "3 x 3")
        self.assertEqual(out["language_meta"]["primary_language"], "gu")
