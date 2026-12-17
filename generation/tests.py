"""
Unit tests for the generation app: interfaces, SeededBankGenerationService, and factory.
"""

import json
from decimal import Decimal
from django.test import TestCase, override_settings

from content.models import Book, Chapter, Question, Topic
from generation.factory import get_generation_service, register_generation_service
from generation.interfaces import QuestionDraft, QuestionGenerationService
from generation.services.seeded_bank import SeededBankGenerationService


class QuestionDraftTests(TestCase):
    """Test QuestionDraft dataclass functionality."""

    def test_draft_instantiation_and_to_dict(self):
        draft = QuestionDraft(
            question_text="What is 2 + 2?",
            question_type="MCQ",
            marks=Decimal("2.00"),
            difficulty="EASY",
            learner_level="BEGINNER",
            correct_answer="4",
            options={"A": "3", "B": "4"},
            source_reference="Page 10",
            topic_id=1,
            topic_name="Basic Arithmetic",
        )

        self.assertEqual(draft.question_text, "What is 2 + 2?")
        self.assertEqual(draft.question_type, "MCQ")
        self.assertEqual(draft.difficulty, "EASY")
        self.assertTrue(draft.is_active)

        data = draft.to_dict()
        self.assertIsInstance(data["marks"], float)
        self.assertEqual(data["marks"], 2.0)
        self.assertEqual(data["correct_answer"], "4")
        self.assertEqual(data["options"], {"A": "3", "B": "4"})

    def test_draft_from_question_model(self):
        book = Book.objects.create(title="Math Grade 10", subject="Mathematics", grade="10")
        chapter = Chapter.objects.create(book=book, title="Algebra", chapter_order=1)
        topic = Topic.objects.create(chapter=chapter, name="Quadratic Equations")
        q = Question.objects.create(
            topic=topic,
            question_text="Solve x^2 - 4 = 0",
            question_type="SHORT_ANSWER",
            marks=Decimal("3.00"),
            difficulty="MEDIUM",
            learner_level="INTERMEDIATE",
            correct_answer="x = ±2",
            source_reference="Exercise 4.1",
        )

        draft = QuestionDraft.from_question(q)
        self.assertEqual(draft.question_text, "Solve x^2 - 4 = 0")
        self.assertEqual(draft.question_type, "SHORT_ANSWER")
        self.assertEqual(draft.marks, Decimal("3.00"))
        self.assertEqual(draft.topic_id, topic.id)
        self.assertEqual(draft.topic_name, "Quadratic Equations")
        self.assertEqual(draft.metadata.get("original_question_id"), q.id)


class SeededBankGenerationServiceTests(TestCase):
    """Test SeededBankGenerationService execution."""

    @classmethod
    def setUpTestData(cls):
        cls.book = Book.objects.create(title="Math Class 10", subject="Math", grade="10")
        cls.chapter = Chapter.objects.create(book=cls.book, title="Real Numbers", chapter_order=1)
        cls.topic1 = Topic.objects.create(chapter=cls.chapter, name="Euclid Division")
        cls.topic2 = Topic.objects.create(chapter=cls.chapter, name="Fundamental Theorem")

        cls.q1 = Question.objects.create(
            topic=cls.topic1,
            question_text="State Euclid's Division Lemma.",
            question_type="SHORT_ANSWER",
            marks=Decimal("2.00"),
            difficulty="EASY",
            learner_level="BEGINNER",
            correct_answer="a = bq + r",
        )
        cls.q2 = Question.objects.create(
            topic=cls.topic1,
            question_text="Which of the following is an irrational number?",
            question_type="MCQ",
            marks=Decimal("1.00"),
            difficulty="EASY",
            learner_level="BEGINNER",
            options={"A": "2", "B": "sqrt(3)", "C": "4", "D": "0.5"},
            correct_answer="B",
        )
        cls.q3 = Question.objects.create(
            topic=cls.topic2,
            question_text="Find the HCF of 96 and 404.",
            question_type="SHORT_ANSWER",
            marks=Decimal("3.00"),
            difficulty="MEDIUM",
            learner_level="INTERMEDIATE",
            correct_answer="4",
        )

    def setUp(self):
        self.service = SeededBankGenerationService()

    def test_generate_all_for_chapter(self):
        drafts = self.service.generate_questions(self.chapter, {})
        self.assertEqual(len(drafts), 3)
        self.assertTrue(all(isinstance(d, QuestionDraft) for d in drafts))

    def test_generate_by_chapter_id_integer(self):
        drafts = self.service.generate_questions(self.chapter.id, {})
        self.assertEqual(len(drafts), 3)

    def test_generate_with_difficulty_and_type_constraints(self):
        drafts = self.service.generate_questions(
            self.chapter,
            {"difficulty": "EASY", "question_type": "MCQ"},
        )
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].question_text, self.q2.question_text)
        self.assertEqual(drafts[0].question_type, "MCQ")

    def test_generate_with_topic_constraint(self):
        drafts = self.service.generate_questions(
            self.chapter,
            {"topic_id": self.topic2.id},
        )
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].question_text, self.q3.question_text)

    def test_generate_with_quantity_constraint(self):
        drafts = self.service.generate_questions(
            self.chapter,
            {"quantity": 2},
        )
        self.assertEqual(len(drafts), 2)

    def test_invalid_chapter_raises_value_error(self):
        with self.assertRaises(ValueError):
            self.service.generate_questions(None, {})


class GenerationFactoryTests(TestCase):
    """Test get_generation_service factory and resolver."""

    def test_default_factory_returns_seeded_bank(self):
        service = get_generation_service()
        self.assertIsInstance(service, SeededBankGenerationService)

    @override_settings(GENERATION_SERVICE_BACKEND="seeded_bank")
    def test_factory_with_explicit_setting(self):
        service = get_generation_service()
        self.assertIsInstance(service, SeededBankGenerationService)

    def test_factory_with_unknown_backend_raises_value_error(self):
        with self.assertRaises(ValueError):
            get_generation_service("non_existent_engine")

    def test_custom_backend_registration(self):
        class MockLLMService(QuestionGenerationService):
            def generate_questions(self, chapter, constraints):
                return [
                    QuestionDraft(
                        question_text="AI Generated Question",
                        question_type="SHORT_ANSWER",
                        marks=Decimal("2.0"),
                        difficulty="MEDIUM",
                        learner_level="INTERMEDIATE",
                        correct_answer="AI Answer",
                    )
                ]

        register_generation_service("mock_llm", MockLLMService)
        service = get_generation_service("mock_llm")
        self.assertIsInstance(service, MockLLMService)
        drafts = service.generate_questions(1, {})
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].question_text, "AI Generated Question")


class DocumentChunkerTests(TestCase):
    """Tests for intelligent document chunking with LaTeX protection."""

    def setUp(self):
        from content_ingestion.chunker import DocumentChunker
        self.chunker = DocumentChunker(default_chunk_size=300, default_overlap=60, min_chunk_size=50)

    def test_short_text_single_chunk(self):
        text = "This is a brief textbook section about Newton's Laws."
        chunks = self.chunker.chunk_text(text)
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].text, text)
        self.assertEqual(chunks[0].total_chunks, 1)

    def test_sliding_window_overlap(self):
        long_text = (
            "Section 1: Thermodynamics.\n\n"
            "The first law of thermodynamics is an adaptation of the law of conservation of energy. "
            "It states that the total energy of an isolated system is constant. "
            "Energy can be transformed from one form to another, but can neither be created nor destroyed. "
            "Heat and work are mutually convertible in thermodynamic processes.\n\n"
            "Section 2: Second Law.\n\n"
            "The second law establishes the concept of entropy as a physical property of a thermodynamic system. "
            "It dictates that heat does not spontaneously flow from a colder body to a hotter body without external work."
        )
        chunks = self.chunker.chunk_text(long_text, chunk_size=200, chunk_overlap=50)
        self.assertGreater(len(chunks), 1)
        # Check that subsequent chunks have overlap
        self.assertGreater(chunks[1].overlap_chars, 0)

    def test_latex_formula_not_severed(self):
        # Place a formula right across the boundary
        formula = "$$\\int_{a}^{b} f(x) dx = F(b) - F(a)$$"
        text = (
            "Here is the Fundamental Theorem of Calculus: "
            + formula
            + ". This connects derivatives with definite integrals in real analysis."
        )
        chunks = self.chunker.chunk_text(text, chunk_size=70, chunk_overlap=20, preserve_latex=True)
        # Verify formula is whole in at least one chunk and never cut in half
        found_whole_formula = False
        for c in chunks:
            if formula in c.text:
                found_whole_formula = True
            # Never contains severed opening or closing
            if "$$" in c.text:
                self.assertEqual(c.text.count("$$") % 2, 0)
        self.assertTrue(found_whole_formula)


class TokenBudgetManagerTests(TestCase):
    """Tests for TokenBudgetManager and priority context fitting."""

    def setUp(self):
        from generation.token_budget import TokenBudgetManager
        self.manager = TokenBudgetManager()

    def test_latex_token_estimation_density(self):
        prose = "The velocity of the particle increases steadily over time."
        math_heavy = "$$x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a} \\cdot \\int_0^\\infty e^{-x^2} dx$$"
        prose_tokens = self.manager.estimate_tokens(prose)
        math_tokens = self.manager.estimate_tokens(math_heavy)
        self.assertGreater(prose_tokens, 0)
        self.assertGreater(math_tokens, 0)
        # Math formula should have higher token density per character
        math_density = math_tokens / len(math_heavy)
        prose_density = prose_tokens / len(prose)
        self.assertGreater(math_density, prose_density)

    def test_calculate_budget_reserves_output(self):
        report = self.manager.calculate_budget(
            model_name="gemini-2.0-flash",
            system_prompt="Generate test questions in JSON format.",
            target_question_count=5,
        )
        self.assertGreater(report.reserved_output_tokens, 1000)
        self.assertGreater(report.context_budget_available, 5000)
        self.assertFalse(report.is_truncated)

    def test_fit_educational_items_preserves_high_priority(self):
        items = [
            {"item_type": "PARAGRAPH", "content": "Narrative intro filler text " * 50},
            {"item_type": "FORMULA", "content": "$$E = mc^2$$"},
            {"item_type": "DEFINITION", "content": "Work is defined as force multiplied by displacement."},
            {"item_type": "PARAGRAPH", "content": "More background historical context " * 50},
        ]
        # Restrict budget so not all items fit
        fitted, report = self.manager.fit_educational_items(items, available_budget=80)
        self.assertTrue(report.is_truncated)
        fitted_types = [item["item_type"] for item in fitted]
        # FORMULA and DEFINITION must be preserved over long paragraphs
        self.assertIn("FORMULA", fitted_types)
        self.assertIn("DEFINITION", fitted_types)


class DuplicateQuestionDetectorTests(TestCase):
    """Tests for DuplicateQuestionDetector similarity scoring and deduplication."""

    def setUp(self):
        from generation.duplicate_detector import DuplicateQuestionDetector
        self.detector = DuplicateQuestionDetector(default_threshold=0.80)

    def test_exact_normalized_match(self):
        q1 = "What is Newton's First Law of Motion?"
        q2 = "what is newton's first law of motion"
        match = self.detector.is_duplicate = self.detector.compare_questions(
            QuestionDraft(question_text=q1, question_type="SHORT_ANSWER", marks=2, difficulty="EASY", learner_level="BEGINNER", correct_answer="Law of inertia"),
            QuestionDraft(question_text=q2, question_type="SHORT_ANSWER", marks=2, difficulty="EASY", learner_level="BEGINNER", correct_answer="Law of inertia"),
        )
        self.assertTrue(match.is_duplicate)
        self.assertEqual(match.reason, "EXACT_NORMALIZED")
        self.assertEqual(match.similarity_score, 1.0)

    def test_paraphrased_similarity_detected(self):
        q1 = "Calculate the acceleration of a car having mass 1000 kg and force 5000 N."
        q2 = "Determine the acceleration of an automobile with mass 1000 kg and net force 5000 N."
        draft1 = QuestionDraft(question_text=q1, question_type="SHORT_ANSWER", marks=3, difficulty="MEDIUM", learner_level="INTERMEDIATE", correct_answer="5 m/s^2")
        draft2 = QuestionDraft(question_text=q2, question_type="SHORT_ANSWER", marks=3, difficulty="MEDIUM", learner_level="INTERMEDIATE", correct_answer="5 m/s^2")
        match = self.detector.compare_questions(draft1, draft2, threshold=0.75)
        self.assertTrue(match.is_duplicate)
        self.assertGreater(match.similarity_score, 0.75)

    def test_distinct_questions_not_flagged(self):
        q1 = "Explain the process of photosynthesis in green plants."
        q2 = "What are the stages of cellular respiration in human cells?"
        draft1 = QuestionDraft(question_text=q1, question_type="LONG_ANSWER", marks=5, difficulty="HARD", learner_level="ADVANCED", correct_answer="Chlorophyll...")
        draft2 = QuestionDraft(question_text=q2, question_type="LONG_ANSWER", marks=5, difficulty="HARD", learner_level="ADVANCED", correct_answer="Glycolysis...")
        match = self.detector.compare_questions(draft1, draft2)
        self.assertFalse(match.is_duplicate)
        self.assertLess(match.similarity_score, 0.50)

    def test_mcq_option_match_detection(self):
        draft1 = QuestionDraft(
            question_text="Which gas is released during photosynthesis?",
            question_type="MCQ",
            marks=1,
            difficulty="EASY",
            learner_level="BEGINNER",
            correct_answer="Oxygen",
            options={"A": "Nitrogen", "B": "Carbon Dioxide", "C": "Oxygen", "D": "Hydrogen"},
        )
        draft2 = QuestionDraft(
            question_text="Identify the gas liberated in photosynthetic reactions.",
            question_type="MCQ",
            marks=1,
            difficulty="EASY",
            learner_level="BEGINNER",
            correct_answer="Oxygen",
            options={"A": "Carbon Dioxide", "B": "Oxygen", "C": "Hydrogen", "D": "Nitrogen"},
        )
        match = self.detector.compare_questions(draft1, draft2)
        self.assertTrue(match.is_duplicate)
        self.assertEqual(match.reason, "MCQ_OPTION_MATCH")

    def test_batch_deduplication_filters_redundant(self):
        batch = [
            QuestionDraft(question_text="What is Ohm's law?", question_type="SHORT_ANSWER", marks=2, difficulty="EASY", learner_level="BEGINNER", correct_answer="V = IR"),
            QuestionDraft(question_text="State Ohm's law formula.", question_type="SHORT_ANSWER", marks=2, difficulty="EASY", learner_level="BEGINNER", correct_answer="V = IR"),
            QuestionDraft(question_text="Define electric current.", question_type="SHORT_ANSWER", marks=2, difficulty="EASY", learner_level="BEGINNER", correct_answer="I = Q/t"),
        ]
        unique, dups = self.detector.filter_batch_duplicates(batch, threshold=0.75)
        self.assertEqual(len(unique), 2)
        self.assertEqual(len(dups), 1)


class LLMQuestionGenerationServiceTests(TestCase):
    """Tests for LLMQuestionGenerationService with provider routing and fallback."""

    @classmethod
    def setUpTestData(cls):
        cls.book = Book.objects.create(title="Physics 12", subject="Physics", grade="12")
        cls.chapter = Chapter.objects.create(book=cls.book, title="Current Electricity", chapter_order=1)
        cls.topic = Topic.objects.create(chapter=cls.chapter, name="Resistance")
        cls.q1 = Question.objects.create(
            topic=cls.topic,
            question_text="What is electrical resistance?",
            question_type="SHORT_ANSWER",
            marks=Decimal("2.00"),
            difficulty="EASY",
            learner_level="BEGINNER",
            correct_answer="Opposition to current",
        )

    def test_factory_resolves_llm_service(self):
        service = get_generation_service("llm")
        from generation.services.llm_generation import LLMQuestionGenerationService
        self.assertIsInstance(service, LLMQuestionGenerationService)

    def test_service_falls_back_when_no_api_key(self):
        from generation.services.llm_generation import LLMQuestionGenerationService
        service = LLMQuestionGenerationService(api_key="")
        drafts = service.generate_questions(self.chapter, {"quantity": 1})
        self.assertEqual(len(drafts), 1)
        # Should gracefully return question from SeededBankGenerationService
        self.assertEqual(drafts[0].question_text, "What is electrical resistance?")
        self.assertEqual(drafts[0].metadata.get("source"), "seeded_bank")

    def test_response_parsing_valid_json(self):
        from generation.services.llm_generation import LLMQuestionGenerationService
        service = LLMQuestionGenerationService(api_key="mock_key")
        mock_json = """
        [
          {
            "question_text": "What is the SI unit of electric potential?",
            "question_type": "MCQ",
            "marks": 1.0,
            "difficulty": "EASY",
            "learner_level": "BEGINNER",
            "correct_answer": "Volt",
            "options": {"A": "Ampere", "B": "Volt", "C": "Ohm", "D": "Watt"},
            "source_reference": "NCERT Page 42"
          }
        ]
        """
        drafts = service._parse_llm_response(mock_json, self.chapter.id, {})
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].question_text, "What is the SI unit of electric potential?")
        self.assertEqual(drafts[0].question_type, "MCQ")
        self.assertEqual(drafts[0].marks, Decimal("1.0"))
        self.assertEqual(drafts[0].options["B"], "Volt")
        self.assertEqual(drafts[0].metadata["source"], "llm_pipeline")

    def test_robust_latex_json_repair_colliding_escapes(self):
        from generation.services.llm_generation import LLMQuestionGenerationService
        # Raw JSON from LLM containing single backslashes for commands that collide with JSON escapes:
        # \text (\t), \frac (\f), \rightarrow (\r), \beta (\b), \neq (\n)
        raw_json = (
            r'[{"question_text": "Calculate $\frac{a}{b}$ where $\text{Output} = 5$ '
            r'and $\rightarrow$ denotes transition with $\beta = 1$ and $\neq 0$.", '
            r'"question_type": "SHORT_ANSWER", "marks": 2.0}]'
        )
        data = LLMQuestionGenerationService._robust_latex_json_repair(raw_json)
        self.assertIsNotNone(data)
        self.assertEqual(len(data), 1)
        q = data[0]["question_text"]
        # Verify backslashes are preserved intact and not converted to control characters
        self.assertIn(r"\text", q)
        self.assertIn(r"\frac", q)
        self.assertIn(r"\rightarrow", q)
        self.assertIn(r"\beta", q)
        self.assertIn(r"\neq", q)
        self.assertNotIn("\x09", q)  # No tab character
        self.assertNotIn("\x0c", q)  # No form feed
        self.assertNotIn("\x0d", q)  # No carriage return
        self.assertNotIn("\x08", q)  # No backspace

    def test_robust_latex_json_repair_trailing_commas_and_truncated(self):
        from generation.services.llm_generation import LLMQuestionGenerationService
        # Trailing comma
        comma_json = r'[{"question_text": "Solve $\alpha + \beta = 0$", "marks": 2.0,},]'
        data = LLMQuestionGenerationService._robust_latex_json_repair(comma_json)
        self.assertIsNotNone(data)
        self.assertEqual(len(data), 1)

        # Truncated JSON array
        trunc_json = (
            r'[{"question_text": "Question 1", "marks": 1.0}, '
            r'{"question_text": "Question 2", "marks": 2.0}, '
            r'{"question_text": "Question 3", "marks": '
        )
        data_trunc = LLMQuestionGenerationService._robust_latex_json_repair(trunc_json)
        self.assertIsNotNone(data_trunc)
        self.assertEqual(len(data_trunc), 2)

    def test_clean_latex_string_matrix_row_breaks(self):
        from generation.services.llm_generation import LLMQuestionGenerationService
        # In a pmatrix, a single \ between cells should be healed to \\
        matrix_input = r"$\begin{pmatrix} 1 & 2 \ 3 & 4 \end{pmatrix}$"
        healed = LLMQuestionGenerationService._clean_latex_string(matrix_input)
        self.assertIn(r"\\", healed)

    def test_sliding_context_window_offset(self):
        from generation.token_budget import TokenBudgetManager
        manager = TokenBudgetManager()
        # Large body of text with distinct sections
        part1 = "Part One: Foundational principles and definitions of motion. " * 30
        part2 = "Part Two: Dynamics of circular motion and centripetal force. " * 30
        part3 = "Part Three: Planetary gravitation and Kepler's laws. " * 30
        full_text = f"{part1}\n\n{part2}\n\n{part3}"

        slice_start, is_trunc_start = manager.fit_context_text(full_text, max_tokens=100, offset_ratio=0.0)
        self.assertTrue(is_trunc_start)
        self.assertIn("Part One", slice_start)
        self.assertNotIn("Part Three", slice_start)

        slice_end, is_trunc_end = manager.fit_context_text(full_text, max_tokens=100, offset_ratio=0.95)
        self.assertTrue(is_trunc_end)
        self.assertIn("Part Three", slice_end)
        self.assertIn("[... Context excerpt begins at mid-chapter section ...]", slice_end)

    def test_inter_batch_prompt_diversity_injection(self):
        from generation.services.llm_generation import LLMQuestionGenerationService
        service = LLMQuestionGenerationService(api_key="dummy_key")
        prev_qs = [
            "[1m MCQ]: What is the SI unit of electric charge?",
            "[2m SHORT_ANSWER]: State Coulomb's law and write its mathematical equation.",
        ]
        prompt = service._build_user_prompt(
            chapter_name="Electrostatics",
            constraints={"question_type": "MCQ", "marks": 1.0},
            context_text="Electric charges and fields overview...",
            quantity=5,
            previously_generated=prev_qs,
        )
        self.assertIn("PREVIOUSLY GENERATED QUESTIONS IN THIS EXAMINATION", prompt)
        self.assertIn("What is the SI unit of electric charge?", prompt)
        self.assertIn("State Coulomb's law", prompt)
        self.assertIn("CRITICAL INTER-BATCH DIVERSITY & NON-REPETITION MANDATE", prompt)
        self.assertIn("STRICT NO-REPETITION", prompt)

    def test_inter_batch_realtime_deduplication(self):
        from unittest.mock import patch
        from generation.services.llm_generation import LLMQuestionGenerationService
        service = LLMQuestionGenerationService(api_key="dummy_key")

        # Mock LLM provider to return identical question for batch 1 and batch 2
        batch1_resp = '[{"question_text": "What is electric flux?", "question_type": "SHORT_ANSWER", "marks": 2.0}]'
        batch2_resp = '[{"question_text": "Define electric flux in a closed surface.", "question_type": "SHORT_ANSWER", "marks": 2.0}]'

        with patch.object(service, "_call_llm_provider", side_effect=[batch1_resp, batch2_resp]):
            # Two batches of 1 question each
            constraints = {
                "quantity": 2,
                "mark_distribution": [
                    {"marks": 2.0, "count": 1, "question_types": ["SHORT_ANSWER"]},
                    {"marks": 2.0, "count": 1, "question_types": ["SHORT_ANSWER"]},
                ],
                "source_text": "Electric flux is the measure of the electric field through a given surface.",
            }
            drafts = service.generate_questions(self.chapter, constraints)
            # Second batch draft should be caught by inter-batch deduplication, leaving 1 accepted from LLM
            # and backfilled to guarantee target quantity of 2
            self.assertEqual(len(drafts), 2)
            # Confirm batch 1 question exists
            self.assertTrue(any("electric flux" in d.question_text.lower() for d in drafts))


class TierCalibrationAndVariantTests(TestCase):
    """Phase 2 tests for 10-tier calibration, paraphrasing, Q<->A inversion, and 100-variant builder."""

    def test_exact_tier_calibration_progression(self):
        from generation.services.tier_variant_engine import build_tier_constraints

        c2 = build_tier_constraints({"total_marks": 20}, 2)
        c3 = build_tier_constraints({"total_marks": 20}, 3)
        c4 = build_tier_constraints({"total_marks": 20}, 4)
        c10 = build_tier_constraints({"total_marks": 20}, 10)

        self.assertEqual(c2["proficiency_tier"], 2)
        self.assertEqual(c2["proficiency_label"], "Explorer")
        self.assertEqual(c2["difficulty"], "EASY")
        self.assertEqual(c3["proficiency_tier"], 3)
        self.assertEqual(c3["proficiency_label"], "Learner")
        self.assertEqual(c4["proficiency_tier"], 4)
        self.assertEqual(c4["proficiency_label"], "Steady")
        self.assertEqual(c4["difficulty"], "MEDIUM")
        self.assertEqual(c10["proficiency_tier"], 10)
        self.assertEqual(c10["proficiency_label"], "Excellent")
        self.assertEqual(c10["difficulty"], "HARD")

    def test_shuffle_mcq_options_preserves_correct_answer_and_guards(self):
        import random
        from generation.services.tier_variant_engine import shuffle_mcq_options

        orig_opts = {"A": "10 N", "B": "25 N", "C": "50 N", "D": "100 N"}
        new_opts, new_ans = shuffle_mcq_options(orig_opts, "B", random.Random(42))
        self.assertEqual(set(new_opts.keys()), {"A", "B", "C", "D"})
        self.assertEqual(new_opts[new_ans], "25 N")

        # Anchor "None of the above" at D
        anchor_opts = {"A": "Alpha", "B": "Beta", "C": "Gamma", "D": "None of the above"}
        new_a_opts, new_a_ans = shuffle_mcq_options(anchor_opts, "A", random.Random(7))
        self.assertEqual(new_a_opts["D"], "None of the above")
        self.assertEqual(new_a_opts[new_a_ans], "Alpha")

        # Do not break cross-letter references like "Both (A) and (B)"
        cross_opts = {"A": "x > 0", "B": "y > 0", "C": "Both (A) and (B)", "D": "z = 0"}
        kept_opts, kept_ans = shuffle_mcq_options(cross_opts, "C", random.Random(9))
        self.assertEqual(kept_opts, cross_opts)
        self.assertEqual(kept_ans, "C")

    def test_paraphrase_inversion_and_100_variant_builder(self):
        import json
        from unittest.mock import patch
        from generation.services.llm_generation import LLMQuestionGenerationService
        from generation.services.tier_variant_engine import (
            ParaphraseAndInversionService,
            VariantPaperBuilder,
        )

        master = [
            {
                "question_id": 1,
                "question_text": "What is the SI unit of force?",
                "question_type": "MCQ",
                "marks": 1.0,
                "options": {"A": "Joule", "B": "Newton", "C": "Watt", "D": "Pascal"},
                "correct_answer": "B",
            },
            {
                "question_id": 2,
                "question_text": "State Ohm's law for electric current $V = IR$.",
                "question_type": "SHORT_ANSWER",
                "marks": 2.0,
                "options": None,
                "correct_answer": "At constant temperature, V is proportional to I.",
            },
            {
                "question_id": 3,
                "question_text": "प्रकाश संश्लेषण की प्रक्रिया समझाइए।",
                "question_type": "SHORT_ANSWER",
                "marks": 2.0,
                "options": None,
                "correct_answer": "पौधे सूर्य के प्रकाश से भोजन बनाते हैं।",
            },
            {
                "question_id": 4,
                "question_text": "Which gas turns lime water milky?",
                "question_type": "MCQ",
                "marks": 1.0,
                "options": {"A": "Oxygen", "B": "Carbon dioxide", "C": "Nitrogen", "D": "Hydrogen"},
                "correct_answer": "B",
            },
        ]

        mocked_ai = [
            {
                "index": 0,
                "variants": [
                    {
                        "question_text": "Which standard unit measures mechanical force?",
                        "options": {"A": "Joule", "B": "Newton", "C": "Watt", "D": "Pascal"},
                        "correct_answer": "B",
                        "variant_mode": "PARAPHRASED",
                        "inversion_applied": False,
                    },
                    {
                        "question_text": "A physical quantity is measured in Newton (N). Identify the quantity.",
                        "options": {"A": "Work", "B": "Force", "C": "Power", "D": "Pressure"},
                        "correct_answer": "B",
                        "variant_mode": "INVERTED",
                        "inversion_applied": True,
                    },
                ],
            },
            {
                "index": 1,
                "variants": [
                    {
                        "question_text": "Define the relationship between voltage $V$ and current $I$ given by Ohm's law.",
                        "options": None,
                        "correct_answer": "At constant temperature, V is proportional to I.",
                        "variant_mode": "PARAPHRASED",
                        "inversion_applied": False,
                    },
                    {
                        "question_text": "When current varies directly with potential difference at constant temperature, name and state the governing law.",
                        "options": None,
                        "correct_answer": "Ohm's Law: V = IR",
                        "variant_mode": "INVERTED",
                        "inversion_applied": True,
                    },
                ],
            },
        ]

        from django.test import override_settings

        llm = LLMQuestionGenerationService(api_key="fake-key")
        with override_settings(GROQ_API_KEY=""), patch.object(llm, "_call_llm_provider", return_value=json.dumps(mocked_ai)):
            v_map = ParaphraseAndInversionService.generate_question_variants_map(
                master, variants_per_question=2, llm_service=llm, paced_delay_sec=0.0
            )

        self.assertEqual(v_map[0][1]["variant_mode"], "INVERTED")
        self.assertTrue(v_map[0][1]["inversion_applied"])
        # Hindi script fallback preserves exact Devanagari text without corruption
        self.assertEqual(v_map[2][0]["question_text"], master[2]["question_text"])

        # Assemble 100 variants in pure Python
        bundles = VariantPaperBuilder.build_paper_variants(
            master,
            variant_count=100,
            variants_map=v_map,
            proficiency_tier=2,
        )
        self.assertEqual(len(bundles), 100)
        self.assertEqual(bundles[0]["questions"][0]["question_text"], master[0]["question_text"])

        # Every generated paper keeps exact marks & valid MCQ answer letter
        unique_signatures = set()
        for b in bundles:
            total_m = sum(q["marks"] for q in b["questions"])
            self.assertEqual(total_m, 6.0)
            for q in b["questions"]:
                if q["question_type"] == "MCQ":
                    self.assertIn(q["correct_answer"], q["options"])
            unique_signatures.add(tuple(q["question_text"] for q in b["questions"]))
        self.assertGreater(len(unique_signatures), 10)

    def test_paper_version_tier_label_preservation(self):
        from django.contrib.auth import get_user_model
        from papers.models import Paper, PaperVersion, get_next_version_label
        from papers.serializers import PaperDetailSerializer

        User = get_user_model()
        u = User.objects.create_user(username="ver_teacher", email="vt@test.edu", password="Pass123!")
        paper = Paper.objects.create(title="Tiered Midterm", created_by=u, subjects=["Science"])

        for tier in (2, 5, 6, 10):
            lbl = get_next_version_label(paper, proficiency_tier=tier, variant_index=1)
            PaperVersion.objects.create(
                paper=paper,
                version_label=lbl,
                proficiency_tier=tier,
                variant_index=1,
                question_snapshot=[{"question_id": 1, "question_text": "Q", "marks": 2.0}],
            )

        serialized = PaperDetailSerializer(paper).data
        tiers_out = [(v["version_label"], v["proficiency_tier"], v["proficiency_label"]) for v in serialized["versions"]]
        self.assertIn(("T2-S1", 2, "Explorer"), tiers_out)
        self.assertIn(("T5-S1", 5, "Focused"), tiers_out)
        self.assertIn(("T6-S1", 6, "Capable"), tiers_out)
        self.assertIn(("T10-S1", 10, "Excellent"), tiers_out)

    def test_shared_cooldown_and_active_model_chain_skips_404_and_503(self):
        from unittest.mock import patch
        from core.ai_quota import clear_all_ai_cooldowns, get_active_model_chain
        from generation.services.llm_generation import LLMQuestionGenerationService

        clear_all_ai_cooldowns()
        chain = get_active_model_chain("gemini-2.5-flash")
        self.assertEqual(chain[0], "gemini-3.5-flash-lite")
        self.assertNotIn("gemini-2.5-flash", chain)
        self.assertNotIn("gemini-1.5-flash", chain)

        called_models: list[str] = []

        class _FakeResp:
            def __init__(self, code: int, payload: dict):
                self.status_code = code
                self._payload = payload
                self.text = str(payload)

            def json(self):
                return self._payload

        def _fake_post(url, json=None, timeout=None):
            m = url.split("/models/")[1].split(":")[0]
            called_models.append(m)
            if m == "gemini-3.5-flash-lite":
                return _FakeResp(503, {"error": "overloaded"})
            return _FakeResp(
                200,
                {"candidates": [{"content": {"parts": [{"text": '[{"question_text":"OK"}]'}]}}]},
            )

        svc = LLMQuestionGenerationService(api_key="fake-key", model_name="gemini-2.5-flash")
        with patch("generation.services.llm_generation.requests.post", side_effect=_fake_post):
            res1 = svc._call_llm_provider("Prompt 1", fast_failover_on_503=True)
            self.assertEqual(res1, '[{"question_text":"OK"}]')
            # First call fails over immediately after 503 on 3.5-flash-lite -> 3.5-flash
            self.assertEqual(called_models, ["gemini-3.5-flash-lite", "gemini-3.5-flash"])

            # Second call within 60s cooldown skips 3.5-flash-lite completely!
            called_models.clear()
            res2 = svc._call_llm_provider("Prompt 2", fast_failover_on_503=True)
            self.assertEqual(res2, '[{"question_text":"OK"}]')
            self.assertEqual(called_models, ["gemini-3.5-flash"])

        clear_all_ai_cooldowns()

    def test_paraphrase_batch_size_15_and_calibrate_master_for_tier(self):
        from unittest.mock import patch
        from generation.services.llm_generation import LLMQuestionGenerationService
        from generation.services.tier_variant_engine import ParaphraseAndInversionService

        master = [
            {
                "question_id": i + 1,
                "question_text": f"Solve linear equation $x + {i + 1} = {i + 5}$.",
                "question_type": "SHORT_ANSWER",
                "marks": 2.0,
                "difficulty": "EASY",
                "learner_level": "BEGINNER",
                "options": None,
                "correct_answer": "4",
                "diagram": {"figure_id": "fig_alg"} if i == 0 else None,
            }
            for i in range(16)
        ]

        llm = LLMQuestionGenerationService(api_key="fake-key")
        call_sizes: list[int] = []

        def _fake_llm(prompt, **kwargs):
            input_items = json.loads(prompt.split("INPUT QUESTIONS:\n", 1)[1])
            call_sizes.append(len(input_items))
            return json.dumps([
                {
                    "index": int(item["index"]),
                    "variants": [
                        {
                            "question_text": f"Find the unknown $x$ given $x + {int(item['index']) + 1} = {int(item['index']) + 5}$.",
                            "options": None,
                            "correct_answer": "4",
                            "variant_mode": "PARAPHRASED",
                            "inversion_applied": False,
                        }
                    ],
                }
                for item in input_items
            ])

        from django.test import override_settings

        with override_settings(GROQ_API_KEY=""), patch.object(llm, "_call_llm_provider", side_effect=_fake_llm):
            v_map = ParaphraseAndInversionService.generate_question_variants_map(
                master, variants_per_question=1, llm_service=llm, paced_delay_sec=0.0
            )
        # 16 questions -> batched as 15 + 1 (2 calls, not 8+8)
        self.assertEqual(call_sizes, [15, 1])
        self.assertEqual(len(v_map), 16)

        # Calibrate Tier 2 -> Tier 7 cleanly
        def _fake_cal(prompt, **kwargs):
            input_items = json.loads(prompt.split("INPUT QUESTIONS:\n", 1)[1])
            return json.dumps([
                {
                    "index": int(item["index"]),
                    "question_text": f"Analyze and rearrange $2x + {int(item['index']) + 3} = {int(item['index']) + 11}$.",
                    "options": None,
                    "correct_answer": "4",
                }
                for item in input_items
            ])

        with override_settings(GROQ_API_KEY=""), patch.object(llm, "_call_llm_provider", side_effect=_fake_cal):
            cal = ParaphraseAndInversionService.calibrate_master_for_tier(
                master[:2], source_tier=2, target_tier=7, llm_service=llm, paced_delay_sec=0.0
            )
        self.assertEqual(len(cal), 2)
        self.assertEqual(cal[0]["difficulty"], "MEDIUM")
        self.assertEqual(cal[0]["learner_level"], "INTERMEDIATE")
        self.assertEqual(cal[0]["marks"], 2.0)
        self.assertEqual(cal[0]["diagram"], {"figure_id": "fig_alg"})

    def test_groq_primary_and_dual_gemini_fallback_with_combined_sibling_pass(self):
        from unittest.mock import MagicMock, patch
        from django.test import override_settings
        from core.ai_quota import clear_all_ai_cooldowns, select_ready_groq_models
        from generation.services.llm_generation import LLMQuestionGenerationService
        from generation.services.tier_variant_engine import ParaphraseAndInversionService

        clear_all_ai_cooldowns()
        self.assertEqual(ParaphraseAndInversionService.recommended_variants_per_question(1), 0)
        self.assertEqual(ParaphraseAndInversionService.recommended_variants_per_question(5), 2)
        self.assertEqual(ParaphraseAndInversionService.recommended_variants_per_question(6), 2)
        self.assertEqual(ParaphraseAndInversionService.recommended_variants_per_question(12), 3)
        self.assertEqual(ParaphraseAndInversionService.recommended_variants_per_question(25), 4)

        llm = LLMQuestionGenerationService(api_key="fake-gemini-key")

        # 0. Verify _call_groq_provider handles HTTP 429 cooldown + fallback to next Groq model cleanly
        resp_429 = MagicMock(status_code=429, text="TPM limit reached", headers={"retry-after": "30"})
        resp_200 = MagicMock(
            status_code=200,
            json=lambda: {
                "choices": [{"message": {"content": '[{"index": 0}]'}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
            },
        )
        with override_settings(GROQ_API_KEY="gsk_fake_key"), patch(
            "generation.services.llm_generation.requests.post", side_effect=[resp_429, resp_200]
        ) as mock_post:
            groq_out = llm._call_groq_provider("test prompt")
        self.assertEqual(groq_out, '[{"index": 0}]')
        self.assertEqual(mock_post.call_count, 2)
        ready_after, _ = select_ready_groq_models(["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"])
        self.assertEqual(ready_after, ["qwen/qwen3.8-27b", "openai/gpt-oss-20b"])

        # Daily TPD exhaustion benches the model beyond 300s (so it isn't retried every 3 min)
        from core.ai_quota import _get_model_cooldown_remaining

        resp_tpd_429 = MagicMock(
            status_code=429,
            text="Rate limit reached for tokens per day (TPD): Limit 200000",
            headers={},
        )
        with override_settings(GROQ_API_KEY="gsk_fake_key"), patch(
            "generation.services.llm_generation.requests.post", side_effect=[resp_tpd_429, resp_200]
        ):
            llm._call_groq_provider("daily test")
        self.assertGreater(_get_model_cooldown_remaining("groq:qwen/qwen3.8-27b"), 3000)
        clear_all_ai_cooldowns()

        # 1. When Groq succeeds, Gemini is NOT called
        with override_settings(GROQ_API_KEY="gsk_fake_key"), patch.object(
            llm, "_call_groq_provider", return_value="[]"
        ) as mock_groq, patch.object(
            llm, "_call_llm_provider", return_value='[{"from": "gemini"}]'
        ) as mock_gem:
            out = llm.call_paraphrase_provider("hello")
        self.assertEqual(out, "[]")
        mock_groq.assert_called_once()
        mock_gem.assert_not_called()

        # 2. When Groq fails/returns None (e.g. 429 or unconfigured), spills cleanly to secondary Gemini chain
        with patch.object(llm, "_call_groq_provider", return_value=None), patch.object(
            llm, "_call_llm_provider", return_value='[{"ok": true}]'
        ) as mock_gem2:
            out2 = llm.call_paraphrase_provider("hello")
        self.assertEqual(out2, '[{"ok": true}]')
        called_chain = mock_gem2.call_args.kwargs.get("preferred_model_chain")
        self.assertIsNotNone(called_chain)
        self.assertEqual(called_chain[0], "gemini-3.1-flash-lite")

        # 3. Single-pass combined calibrate_and_paraphrase_for_tier preserves schema & diagrams
        anchor_qs = [
            {
                "question_id": 101,
                "question_text": "Solve $x + 2 = 7$.",
                "question_type": "SHORT_ANSWER",
                "marks": 3.0,
                "options": None,
                "correct_answer": "5",
                "diagram": {"figure_id": "fig_1"},
            }
        ]

        def _fake_combined(prompt, **kwargs):
            return json.dumps([
                {
                    "index": 0,
                    "master": {
                        "question_text": "Solve for $x$: $2x + 3 = 13$.",
                        "options": None,
                        "correct_answer": "5",
                    },
                    "variants": [
                        {
                            "question_text": "Determine $x$ satisfying $2x + 3 = 13$.",
                            "options": None,
                            "correct_answer": "5",
                            "variant_mode": "PARAPHRASED",
                            "inversion_applied": False,
                        },
                        {
                            "question_text": "If $x = 5$ solves $2x + b = 13$, find $b$.",
                            "options": None,
                            "correct_answer": "3",
                            "variant_mode": "INVERTED",
                            "inversion_applied": True,
                        },
                    ],
                }
            ])

        with patch.object(llm, "call_paraphrase_provider", side_effect=_fake_combined):
            cal_master, v_map = ParaphraseAndInversionService.calibrate_and_paraphrase_for_tier(
                anchor_qs,
                source_tier=5,
                target_tier=6,
                variants_per_question=2,
                llm_service=llm,
                paced_delay_sec=0.0,
            )
        self.assertEqual(len(cal_master), 1)
        self.assertEqual(cal_master[0]["marks"], 3.0)
        self.assertEqual(cal_master[0]["diagram"], {"figure_id": "fig_1"})
        self.assertIn("2x + 3 = 13", cal_master[0]["question_text"])
        self.assertEqual(len(v_map[0]), 2)
        self.assertTrue(v_map[0][1]["inversion_applied"])

        # 4. Sibling 2..6 sets optimize down to 1 AI rewrite (+ sibling master = 2 versions/Q)
        self.assertEqual(ParaphraseAndInversionService.recommended_variants_per_question(5, is_sibling=True), 1)
        self.assertEqual(ParaphraseAndInversionService.recommended_variants_per_question(6, is_sibling=True), 1)
        self.assertEqual(ParaphraseAndInversionService.recommended_variants_per_question(7, is_sibling=True), 2)

        # 5. provider_mode="gemini_secondary" bypasses Groq cleanly for Dual-API Worker 2B
        with override_settings(GROQ_API_KEY="gsk_fake_key"), patch.object(
            llm, "_call_groq_provider", return_value="[]"
        ) as mock_groq_skip, patch.object(
            llm, "_call_llm_provider", return_value='[{"via": "sec_gemini"}]'
        ) as mock_sec_gem:
            out_sec = llm.call_paraphrase_provider("hello", provider_mode="gemini_secondary")
        self.assertEqual(out_sec, '[{"via": "sec_gemini"}]')
        mock_groq_skip.assert_not_called()
        mock_sec_gem.assert_called_once()

        # 6. Timeout on Gemini breaks immediately (never hangs 2x timeout_sec) & generate_questions spills to Groq
        import requests as _req
        clear_all_ai_cooldowns()
        with patch(
            "generation.services.llm_generation.requests.post", side_effect=_req.exceptions.ReadTimeout("timed out")
        ) as mock_to:
            res_to = llm._call_llm_provider("Prompt", preferred_model_chain=["gemini-3.8-flash"], fast_failover_on_503=True)
        self.assertIsNone(res_to)
        self.assertEqual(mock_to.call_count, 1)

        with override_settings(GROQ_API_KEY="gsk_fake_key"), patch.object(
            llm, "_call_llm_provider", return_value=None
        ), patch.object(
            llm,
            "_call_groq_provider",
            return_value=json.dumps([
                {
                    "question_text": "Groq rescue question text?",
                    "question_type": "SHORT_ANSWER",
                    "marks": 2,
                    "difficulty": "MEDIUM",
                    "learner_level": "INTERMEDIATE",
                    "options": None,
                    "correct_answer": "Rescue answer.",
                }
            ]),
        ) as mock_master_groq:
            rescued = llm.generate_questions(
                None,
                {"source_text": "Newton second law F = ma", "quantity": 1, "marks_per_question": 2},
                paced=False,
            )
        mock_master_groq.assert_called_once()
        self.assertEqual(len(rescued), 1)
        self.assertIn("Groq rescue", rescued[0].question_text)
        clear_all_ai_cooldowns()

    def test_hindi_non_ascii_token_budget_and_dedup_buffer(self):
        from unittest.mock import patch, MagicMock
        from core.ai_quota import clear_all_ai_cooldowns, _get_model_cooldown_remaining
        from generation.services.llm_generation import LLMQuestionGenerationService
        from generation.token_budget import TokenBudgetManager

        # 1. Non-ASCII (Hindi Devanagari) text must not be underestimated as 4 chars/token
        bm = TokenBudgetManager()
        hindi_text = (
            "पादप जगत में शैवाल, ब्रायोफाइट और टेरिडोफाइट प्रमुख वर्ग हैं। प्रकाश संश्लेषण की क्रिया क्लोरोफिल द्वारा होती है। "
            * 120
        )
        est_tok = bm.estimate_tokens(hindi_text, "gemini-3.5-flash-lite")
        self.assertGreater(est_tok, len(hindi_text) * 0.9)

        compact_hi, was_trunc = bm.fit_context_text(hindi_text, max_tokens=2200, model_name="gemini-3.5-flash-lite")
        self.assertTrue(was_trunc)
        self.assertLessEqual(bm.estimate_tokens(compact_hi, "gemini-3.5-flash-lite"), 2250)

        # 2. HTTP 413 on Groq must not bench a healthy model with a false cooldown
        clear_all_ai_cooldowns()
        llm = LLMQuestionGenerationService(api_key="test_key")
        resp_413 = MagicMock(status_code=413, text='{"error":{"message":"Request too large"}}', headers={})
        with self.settings(GROQ_API_KEY="gsk_fake_key"), patch(
            "generation.services.llm_generation.requests.post", return_value=resp_413
        ):
            out = llm._call_groq_provider("huge hindi prompt")
        self.assertIsNone(out)
        self.assertEqual(_get_model_cooldown_remaining("openai/gpt-oss-120b"), 0)
        clear_all_ai_cooldowns()

        # 3. Buffered batch generation preserves exact target_quantity & mark_distribution without heuristic backfill
        call_quantities = []
        distinct_topics = [
            "chlorophyll pigment absorption spectrum", "mitochondrial ATP synthase gradient",
            "bryophyte gametophyte dominant phase", "pteridophyte vascular xylem tracheids",
            "gymnosperm naked ovule pollination", "angiosperm double fertilization endosperm",
            "brown algae fucoxanthin laminarin storage", "red algae phycoerythrin agar agar",
            "moss protonema leafy stage development", "liverwort gemma cup asexual reproduction",
            "photosystem II photolysis of water", "Calvin cycle RuBisCO carbon fixation",
            "C4 Hatch Slack bundle sheath pathway", "photorespiration peroxisome glycolate cycle",
            "chemiosmotic proton motive hypothesis", "fermentation pyruvate ethanol dehydrogenase",
            "Krebs tricarboxylic acid citrate isomer", "cytochrome oxidase electron transport",
            "vernalization cold flowering stimulus", "photoperiodism phytochrome short day plant",
        ]

        def _fake_llm(user_prompt, **kwargs):
            import re as _re
            m = _re.search(r"TARGET QUANTITY:\s*(\d+)\s*questions", user_prompt)
            qty = int(m.group(1)) if m else 5
            call_quantities.append(qty)
            m_marks = _re.search(r"Marks per Question:\s*([\d.]+)", user_prompt)
            mks = float(m_marks.group(1)) if m_marks else 1.0
            base_offset = sum(call_quantities[:-1])
            items = [
                {
                    "question_text": f"Explain {distinct_topics[(base_offset + i) % len(distinct_topics)]} in detail?",
                    "question_type": "SHORT_ANSWER",
                    "marks": mks,
                    "difficulty": "MEDIUM",
                    "learner_level": "INTERMEDIATE",
                    "options": None,
                    "correct_answer": f"Detailed solution for {distinct_topics[(base_offset + i) % len(distinct_topics)]}.",
                }
                for i in range(qty)
            ]
            return json.dumps(items)

        with patch.object(llm, "_call_llm_provider", side_effect=_fake_llm), patch.object(
            llm, "_generate_from_source_text_fallback"
        ) as mock_fb:
            drafts = llm.generate_questions(
                None,
                {
                    "source_text": "Detailed textbook notes on photosynthesis and cellular respiration. " * 20,
                    "quantity": 18,
                    "mark_distribution": [
                        {"marks": 1, "count": 10, "question_types": ["SHORT_ANSWER"]},
                        {"marks": 2, "count": 8, "question_types": ["SHORT_ANSWER"]},
                    ],
                },
                paced=False,
            )
        # Buffered total requested > 18 across existing batches, zero heuristic backfill, exact 18 & exact mark counts
        mock_fb.assert_not_called()
        self.assertGreater(sum(call_quantities), 18)
        self.assertEqual(len(drafts), 18)
        self.assertEqual(sum(1 for d in drafts if round(float(d.marks), 1) == 1.0), 10)
        self.assertEqual(sum(1 for d in drafts if round(float(d.marks), 1) == 2.0), 8)



