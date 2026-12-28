from django.test import SimpleTestCase

from generation.services.language_service import (
    analyze_text_languages,
    compute_translation_stats,
    detect_answer_language,
    format_exam_medium_label,
    get_bilingual_header_labels,
    normalize_language_code,
    strip_non_prose_for_detection,
    validate_question_language,
)


class LanguageServiceTests(SimpleTestCase):
    def test_math_formulas_do_not_inflate_english_percent(self):
        text = (
            r"જો $A = \begin{bmatrix} 1 & 2 \\ 3 & 4 \end{bmatrix}$ અને "
            r"$B = \begin{bmatrix} 5 & 6 \\ 7 & 8 \end{bmatrix}$ હોય, "
            r"તો ગુણાકાર $AB$ ની કિંમત અને $\sin^2\theta + \cos^2\theta = 1$ શોધો."
        )
        prose = strip_non_prose_for_detection(text)
        self.assertNotIn("bmatrix", prose)
        self.assertNotIn("sin", prose)

        report = analyze_text_languages(text)
        self.assertEqual(report["default_language"], "gu")
        self.assertEqual(report["breakdown"][0]["percent"], 100.0)
        # English must ALWAYS appear as a selectable option even with 0% English in PDF
        opt_codes = [o["code"] for o in report["selectable_options"]]
        self.assertIn("gu", opt_codes)
        self.assertIn("en", opt_codes)
        en_opt = next(o for o in report["selectable_options"] if o["code"] == "en")
        self.assertEqual(en_opt["reason"], "always_available")

    def test_mixed_gujarati_english_hindi_report_and_translation_stats(self):
        gu_chunk = "શ્રેણિક ગુણાકાર માટે પાયાની શરતનું પાલન થવું જરૂરી છે અને તેની કક્ષા શોધો. " * 6
        en_chunk = "Calculate the product of the two given matrices and state its order clearly. " * 2
        hi_chunk = "निम्नलिखित आव्यूहों का गुणनफल ज्ञात कीजिए। "
        report = analyze_text_languages(gu_chunk + en_chunk + hi_chunk)

        codes = [b["code"] for b in report["breakdown"]]
        self.assertEqual(codes[0], "gu")
        self.assertIn("en", codes)
        self.assertIn("hi", codes)
        self.assertAlmostEqual(sum(b["percent"] for b in report["breakdown"]), 100.0, places=1)

        # Choosing Gujarati (majority) vs choosing Hindi (minority -> translation_heavy!)
        gu_stats = compute_translation_stats(report, "gu")
        hi_stats = compute_translation_stats(report, "hi")
        self.assertGreater(gu_stats["matching_percent"], 50.0)
        self.assertTrue(hi_stats["translation_heavy"])
        self.assertGreater(hi_stats["needs_translation_percent"], 75.0)

    def test_devanagari_disambiguation_confident_and_ambiguous(self):
        hi_text = "निम्नलिखित प्रश्नों के सही उत्तर चुनिए और बताइए कि यह समीकरण क्यों सत्य है और इसका मान क्या होगा।"
        hi_report = analyze_text_languages(hi_text)
        self.assertEqual(hi_report["default_language"], "hi")
        self.assertEqual(hi_report["ambiguous_groups"], [])

        mr_text = "खालीलपैकी योग्य पर्याय निवडा आणि या प्रश्नाचे उत्तर लिहा कारण हे समीकरण सत्य आहे की नाही ते स्पष्ट करा."
        mr_report = analyze_text_languages(mr_text)
        self.assertEqual(mr_report["default_language"], "mr")
        self.assertEqual(mr_report["ambiguous_groups"], [])

        sa_text = "अधोलिखितानां प्रश्नानाम् उत्तराणि लिखत। तत्र सः अस्ति इति कथम् भवति? किम् उदाहरणम् अस्ति।"
        sa_report = analyze_text_languages(sa_text)
        self.assertEqual(sa_report["default_language"], "sa")
        self.assertEqual(sa_report["ambiguous_groups"], [])

        # Short generic Devanagari with no decisive stopwords -> flagged ambiguous with all 3 candidates
        ambig_text = "प्रकाश ऊर्जा"
        ambig_report = analyze_text_languages(ambig_text)
        self.assertEqual(len(ambig_report["ambiguous_groups"]), 1)
        cand_codes = [c["code"] for c in ambig_report["ambiguous_groups"][0]["candidates"]]
        self.assertEqual(set(cand_codes), {"hi", "sa", "mr"})
        opt_codes = {o["code"] for o in ambig_report["selectable_options"]}
        self.assertTrue({"hi", "sa", "mr", "en"}.issubset(opt_codes))

    def test_urdu_disambiguation_and_rtl_flag(self):
        ur_text = "مندرجہ ذیل سوالات کے درست جوابات لکھیں۔ یہ کیسے ہوتا ہے اور اس کا فارمولا کیا ہے؟"
        report = analyze_text_languages(ur_text)
        self.assertEqual(report["default_language"], "ur")
        self.assertEqual(report["ambiguous_groups"], [])
        ur_opt = next(o for o in report["selectable_options"] if o["code"] == "ur")
        self.assertTrue(ur_opt["rtl"])

    def test_validate_question_catches_matrices_pdf_english_drift(self):
        # Exact leak pattern from user's Gujarati PDF (Q7 / Q11)
        leaked = {
            "question_text": (
                "Does matrix multiplication follow the commutative law, meaning "
                "$AB = BA$ whenever both products are defined?"
            ),
            "question_text_en": (
                "Does matrix multiplication follow the commutative law, meaning "
                "$AB = BA$ whenever both products are defined?"
            ),
            "correct_answer": "No, matrix multiplication is not commutative in general.",
            "correct_answer_en": "No, matrix multiplication is not commutative in general.",
        }
        issues = validate_question_language(leaked, "gu")
        codes = {i["code"] for i in issues}
        self.assertIn("wrong_language_english_drift", codes)

    def test_validate_question_catches_foreign_script_and_missing_english(self):
        bad_q = {
            "question_text": "શ્રેણિકની કક્ષા ज्ञात कीजिए।",
            "options": {"A": "૨ × ૨", "B": "૩ × ૩", "C": "૨ × ૩", "D": "૩ × ૨"},
            "correct_answer": "A",
        }
        issues = validate_question_language(bad_q, "gu")
        codes = {i["code"] for i in issues}
        self.assertIn("foreign_regional_script", codes)
        self.assertIn("missing_english_companion", codes)
        self.assertIn("missing_english_options", codes)

    def test_validate_clean_bilingual_gujarati_and_urdu_questions_pass(self):
        clean_gu = {
            "question_text": r"જો શ્રેણિક $A$ ની કક્ષા $m \times n$ અને $B$ ની કક્ષા $n \times p$ હોય, તો $AB$ ની કક્ષા કઈ હશે?",
            "question_text_en": r"If matrix $A$ has order $m \times n$ and $B$ has order $n \times p$, what is the order of $AB$?",
            "options": {"A": r"$n \times n$", "B": r"$m \times p$", "C": r"$m \times n$", "D": r"$p \times m$"},
            "options_en": {"A": r"$n \times n$", "B": r"$m \times p$", "C": r"$m \times n$", "D": r"$p \times m$"},
            "correct_answer": "B",
            "correct_answer_en": "B",
        }
        self.assertEqual(validate_question_language(clean_gu, "gu"), [])

        clean_ur = {
            "question_text": "کھاتہ داری کی تعریف کریں۔",
            "question_text_en": "Define accounting.",
            "correct_answer": "مالی لین دین کو درج کرنے اور تجزیہ کرنے کا عمل۔",
            "correct_answer_en": "The process of recording and analyzing financial transactions.",
        }
        self.assertEqual(validate_question_language(clean_ur, "ur"), [])

    def test_detect_answer_language_for_auto_grading(self):
        self.assertEqual(detect_answer_language("42", fallback_lang="gu"), "gu")
        self.assertEqual(detect_answer_language(r"$\frac{3}{2}$", fallback_lang="hi"), "hi")
        self.assertEqual(detect_answer_language("प्रकाश संश्लेषण की क्रिया होती है।"), "hi")
        self.assertEqual(detect_answer_language("ગુણાકાર શક્ય નથી કારણ કે સ્તંભ અને હાર સરખા નથી."), "gu")
        self.assertEqual(detect_answer_language("Yeh formula isliye lagta hai kyunki dono barabar hain"), "hinglish")
        self.assertEqual(detect_answer_language("Aa gunakar nathi thay karan ke kaksa alag che"), "gujlish")
        self.assertEqual(detect_answer_language("Matrix multiplication is not commutative."), "en")

    def test_bilingual_header_labels_and_normalization(self):
        self.assertEqual(normalize_language_code("Gujarati"), "gu")
        self.assertEqual(normalize_language_code("اردو"), "ur")
        self.assertEqual(format_exam_medium_label("ur"), "URDU & ENGLISH")
        self.assertEqual(format_exam_medium_label("en"), "ENGLISH")

        gu_hdr = get_bilingual_header_labels("gu")
        self.assertTrue(gu_hdr["bilingual"])
        self.assertIn("Section A", gu_hdr["section_a_title"]["combined"])
        self.assertIn("વિભાગ A", gu_hdr["section_a_title"]["combined"])

        en_hdr = get_bilingual_header_labels("en")
        self.assertFalse(en_hdr["bilingual"])
        self.assertEqual(en_hdr["section_a_title"]["combined"], "Section A — Multiple Choice Questions")
