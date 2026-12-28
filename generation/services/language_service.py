"""
generation/services/language_service.py

Zero-dependency, deterministic language detection, script-purity validation,
bilingual header translation dictionary, and per-answer language detection.

Used across:
- Stage 01 (PaperSetupPage / PdfInspectionService): PDF language content report.
- Stage 02 (PaperConfigurePage): confidence-aware selector + translation notice.
- Phase 3 (llm_generation / tier_variant_engine): bilingual output & drift repair.
- Phase 4 (PrintablePaperSheet / pdf_export / docx_export / scorecard_pdf): bilingual rendering.
- Phase 5 (ai_grader): per-answer language detection & matching feedback.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

LANGUAGE_DEFAULT_TRANSLATION_THRESHOLD = 25.0

# ---------------------------------------------------------------------------
# Supported Language Registry
# ---------------------------------------------------------------------------

SUPPORTED_LANGUAGES: Dict[str, Dict[str, Any]] = {
    "en": {
        "code": "en",
        "label": "English",
        "native_label": "English",
        "script": "latin",
        "rtl": False,
    },
    "gu": {
        "code": "gu",
        "label": "Gujarati",
        "native_label": "ગુજરાતી",
        "script": "gujarati",
        "rtl": False,
    },
    "hi": {
        "code": "hi",
        "label": "Hindi",
        "native_label": "हिन्दी",
        "script": "devanagari",
        "rtl": False,
    },
    "sa": {
        "code": "sa",
        "label": "Sanskrit",
        "native_label": "संस्कृतम्",
        "script": "devanagari",
        "rtl": False,
    },
    "mr": {
        "code": "mr",
        "label": "Marathi",
        "native_label": "मराठी",
        "script": "devanagari",
        "rtl": False,
    },
    "ur": {
        "code": "ur",
        "label": "Urdu",
        "native_label": "اردو",
        "script": "arabic",
        "rtl": True,
    },
    "ar": {
        "code": "ar",
        "label": "Arabic",
        "native_label": "العربية",
        "script": "arabic",
        "rtl": True,
    },
    "fa": {
        "code": "fa",
        "label": "Persian",
        "native_label": "فارسی",
        "script": "arabic",
        "rtl": True,
    },
    "bn": {
        "code": "bn",
        "label": "Bengali",
        "native_label": "বাংলা",
        "script": "bengali",
        "rtl": False,
    },
    "ta": {
        "code": "ta",
        "label": "Tamil",
        "native_label": "தமிழ்",
        "script": "tamil",
        "rtl": False,
    },
    "te": {
        "code": "te",
        "label": "Telugu",
        "native_label": "తెలుగు",
        "script": "telugu",
        "rtl": False,
    },
    "kn": {
        "code": "kn",
        "label": "Kannada",
        "native_label": "ಕನ್ನಡ",
        "script": "kannada",
        "rtl": False,
    },
    "ml": {
        "code": "ml",
        "label": "Malayalam",
        "native_label": "മലയാളം",
        "script": "malayalam",
        "rtl": False,
    },
    "pa": {
        "code": "pa",
        "label": "Punjabi",
        "native_label": "ਪੰਜਾਬੀ",
        "script": "gurmukhi",
        "rtl": False,
    },
    "or": {
        "code": "or",
        "label": "Odia",
        "native_label": "ଓଡ଼ିଆ",
        "script": "odia",
        "rtl": False,
    },
}

# Script Unicode ranges (excluding digits & punctuation where possible)
SCRIPT_RANGES: List[Tuple[str, re.Pattern[str]]] = [
    ("gujarati", re.compile(r"[\u0A80-\u0AE5\u0AF0-\u0AFF]")),
    ("devanagari", re.compile(r"[\u0900-\u0965\u0970-\u097F]")),
    ("arabic", re.compile(r"[\u0600-\u065F\u066A-\u06EF\u06FA-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")),
    ("bengali", re.compile(r"[\u0980-\u09E5\u09F0-\u09FF]")),
    ("tamil", re.compile(r"[\u0B80-\u0BE5\u0BF0-\u0BFF]")),
    ("telugu", re.compile(r"[\u0C00-\u0C65\u0C70-\u0C7F]")),
    ("kannada", re.compile(r"[\u0C80-\u0CE5\u0CF0-\u0CFF]")),
    ("malayalam", re.compile(r"[\u0D00-\u0D65\u0D70-\u0D7F]")),
    ("gurmukhi", re.compile(r"[\u0A00-\u0A65\u0A70-\u0A7F]")),
    ("odia", re.compile(r"[\u0B00-\u0B65\u0B70-\u0B7F]")),
    ("latin", re.compile(r"[A-Za-z]")),
]

SCRIPT_TO_SINGLE_LANG: Dict[str, str] = {
    "latin": "en",
    "gujarati": "gu",
    "bengali": "bn",
    "tamil": "ta",
    "telugu": "te",
    "kannada": "kn",
    "malayalam": "ml",
    "gurmukhi": "pa",
    "odia": "or",
}

SHARED_SCRIPT_CANDIDATES: Dict[str, List[str]] = {
    "devanagari": ["hi", "sa", "mr"],
    "arabic": ["ur", "ar", "fa"],
}

# Stopword & marker heuristics for shared-script disambiguation
_DEVANAGARI_MARKERS: Dict[str, set[str]] = {
    "hi": {
        "है", "हैं", "था", "थी", "थे", "का", "की", "के", "को", "में", "से", "पर",
        "और", "या", "नहीं", "क्या", "क्यों", "कैसे", "कौन", "यह", "वह", "ये", "वे",
        "इस", "उस", "जो", "तो", "भी", "ही", "करें", "लिखें", "बताइए", "समझाइए",
        "निम्नलिखित", "उत्तर", "प्रश्न", "सही", "विकल्प", "चुनिए", "ज्ञात", "कीजिए",
        "होता", "होती", "होते", "जाता", "जाती", "लिए", "साथ", "द्वारा", "यदि", "तथा",
    },
    "mr": {
        "आहे", "आहेत", "नाही", "नाहीत", "मध्ये", "किंवा", "आणि", "करून", "केले",
        "होते", "होती", "होता", "त्या", "त्याच्या", "या", "हे", "ती", "ते", "हा",
        "काय", "कसे", "कोण", "कोणते", "द्या", "लिहा", "सांगा", "निवडा", "योग्य",
        "पर्याय", "खालीलपैकी", "प्रश्न", "उत्तर", "साठी", "मुळे", "वरील", "असते",
        "झाले", "घेतले", "म्हणजे", "जर", "तर", "पुढील", "शोधून", "काढा", "स्पष्ट",
    },
    "sa": {
        "अस्ति", "सन्ति", "भवति", "भवन्ति", "नास्ति", "इति", "अपि", "एव", "तत्र",
        "यत्र", "अत्र", "कथम्", "किम्", "कः", "का", "के", "सः", "सा", "तत्",
        "एतत्", "तेन", "तस्य", "अस्य", "लिखत", "उत्तरत", "पठत", "चिनुत", "अधोलिखित",
        "प्रश्नानाम्", "उत्तराणि", "श्लोकम्", "अर्थः", "प्रदत्त", "वाक्ये", "पदे",
        "विभक्तिः", "वचनम्", "धातुः", "सन्धिः", "समासः", "प्रत्ययः", "उदाहरणम्",
    },
}

_ARABIC_MARKERS: Dict[str, set[str]] = {
    "ur": {
        "ہے", "ہیں", "تھا", "تھی", "تھے", "کا", "کی", "کے", "کو", "میں", "سے", "پر",
        "اور", "یا", "نہیں", "کیا", "کیسے", "کون", "یہ", "وہ", "اس", "ان", "جو", "تو",
        "بھی", "ہی", "کریں", "لکھیں", "بتائیں", "سوال", "جواب", "درست", "منتخب",
        "معلوم", "کیجیے", "ہوتا", "ہوتی", "لیے", "ساتھ", "ذیل", "مندرجہ", "اگر",
    },
    "ar": {
        "في", "من", "إلى", "على", "عن", "مع", "هذا", "هذه", "ذلك", "تلك", "التي",
        "الذي", "الذين", "ما", "ماذا", "لماذا", "كيف", "أين", "متى", "هل", "لا",
        "نعم", "هو", "هي", "هم", "أن", "إن", "كان", "كانت", "يكون", "أو", "ثم",
        "اختر", "الإجابة", "الصحيحة", "أجب", "السؤال", "التالي", "بين", "حيث",
    },
    "fa": {
        "است", "هست", "نیست", "بود", "بودند", "شد", "شدند", "در", "از", "به", "با",
        "برای", "این", "آن", "که", "را", "و", "یا", "نه", "چه", "چرا", "چگونه",
        "کدام", "می", "شود", "کند", "کنید", "بنویسید", "پاسخ", "صحیح", "گزینه",
        "انتخاب", "سوال", "زیر", "اگر", "زیرا", "اما", "ولی", "هم", "تا",
    },
}

_URDU_UNIQUE_CHARS = re.compile(r"[ٹڈڑںےھچپگژ]")
_MARATHI_UNIQUE_CHARS = re.compile(r"[ळ]")

# Common English function words to detect prose drift vs isolated math symbols/units
_ENGLISH_PROSE_WORDS = {
    "the", "is", "are", "was", "were", "be", "been", "being", "a", "an", "and", "or",
    "of", "to", "in", "for", "on", "with", "at", "by", "from", "as", "into", "that",
    "this", "these", "those", "it", "its", "if", "then", "else", "when", "where",
    "which", "what", "who", "whom", "whose", "why", "how", "find", "calculate",
    "determine", "prove", "show", "verify", "evaluate", "simplify", "solve", "explain",
    "define", "state", "describe", "compare", "list", "write", "give", "using", "given",
    "following", "matrix", "expression", "equation", "formula", "value", "values",
    "necessary", "substitutions", "standard", "identities", "reduction", "meaning",
    "whenever", "both", "products", "defined", "follow", "commutative", "law", "does",
    "form", "final", "exists", "also", "then", "not", "true", "false", "correct",
    "answer", "option", "choose", "select", "below", "above", "respectively", "between",
    "number", "sum", "product", "difference", "ratio", "area", "volume", "speed",
    "velocity", "acceleration", "force", "mass", "energy", "power", "work", "current",
    "voltage", "resistance", "reaction", "solution", "acid", "base", "salt", "cell",
    "process", "function", "system", "account", "balance", "debit", "credit", "profit",
    "loss", "journal", "ledger", "entry", "steps", "reason", "because", "therefore",
    "thus", "hence", "where", "let", "assume", "consider", "suppose", "since",
}

# Standard math/unit tokens that are allowed inside non-English primary blocks
_ALLOWED_SYMBOLIC_TOKENS = {
    "sin", "cos", "tan", "cot", "sec", "csc", "cosec", "sinh", "cosh", "tanh",
    "log", "ln", "exp", "lim", "det", "adj", "tr", "rank", "mod", "max", "min",
    "lhs", "rhs", "gcd", "lcm", "hcf", "ap", "gp", "hp", "si", "ci", "ph", "emf",
    "dna", "rna", "atp", "adp", "gdp", "gst", "vat", "lf", "dr", "cr", "ac",
    "mcq", "vsa", "sa", "la", "fig", "eq", "rs", "inr", "usd",
    "cm", "mm", "km", "mg", "kg", "ml", "hz", "khz", "mhz", "ghz", "pa", "kpa",
    "nm", "pm", "ev", "mol", "atm", "cal", "kcal", "amp", "ohm", "deg", "rad",
    "aq", "vs", "etc", "ie", "eg",
}

# Regional Hinglish / Gujlish hint words for per-answer detection
_HINGLISH_WORDS = {
    "hai", "hain", "tha", "thi", "the", "nahi", "kya", "kyun", "kaise", "aur",
    "mein", "par", "se", "ko", "ke", "ka", "ki", "hota", "hoti", "hote", "liye",
    "matlab", "isliye", "kyunki", "agar", "jab", "tab", "bhai", "yeh", "woh",
    "iska", "uska", "banta", "milta", "nikalta", "barabar", "zyada", "kam",
}
_GUJLISH_WORDS = {
    "che", "chhe", "nathi", "shu", "shun", "kem", "ane", "athva", "ma", "thi",
    "nu", "ni", "na", "no", "hoy", "hatu", "hato", "hati", "etle", "karan",
    "jyare", "tyare", "aa", "te", "eno", "eni", "male", "malse", "thay", "thase",
    "badal", "sarkhu", "vadhare", "ochu",
}

_FILENAME_HINTS: List[Tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:guj(?:arati)?|gseb_gu)\b", re.I), "gu"),
    (re.compile(r"\b(?:hin(?:di)?|khat\d*)\b", re.I), "hi"),
    (re.compile(r"\b(?:san(?:skrit)?|khsk\d*)\b", re.I), "sa"),
    (re.compile(r"\b(?:mar(?:athi)?)\b", re.I), "mr"),
    (re.compile(r"\b(?:urd(?:u)?)\b", re.I), "ur"),
    (re.compile(r"\b(?:ara(?:bic)?)\b", re.I), "ar"),
    (re.compile(r"\b(?:per(?:sian)?|farsi)\b", re.I), "fa"),
    (re.compile(r"\b(?:ben(?:gali)?|bangla)\b", re.I), "bn"),
    (re.compile(r"\b(?:tam(?:il)?)\b", re.I), "ta"),
    (re.compile(r"\b(?:tel(?:ugu)?)\b", re.I), "te"),
    (re.compile(r"\b(?:kan(?:nada)?)\b", re.I), "kn"),
    (re.compile(r"\b(?:mal(?:ayalam)?)\b", re.I), "ml"),
    (re.compile(r"\b(?:pun(?:jabi)?|gurmukhi)\b", re.I), "pa"),
    (re.compile(r"\b(?:odi(?:a)?|oriya)\b", re.I), "or"),
    (re.compile(r"\b(?:eng(?:lish)?)\b", re.I), "en"),
]

_NON_PROSE_STRIP_RE = re.compile(
    r"```[\s\S]*?```|"
    r"\$\$[\s\S]*?\$\$|"
    r"\\\[[\s\S]*?\\\]|"
    r"\$[^\$]+?\$|"
    r"\\\([\s\S]*?\\\)|"
    r"https?://\S+|"
    r"\bfig_p\d+_[a-zA-Z0-9_]+\b|"
    r"\\[a-zA-Z]+|"
    r"\[page\s*\d+\]|"
    r"---+",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Static Bilingual Header Dictionary (Zero LLM calls)
# ---------------------------------------------------------------------------

_BASE_EN_HEADERS: Dict[str, str] = {
    "exam_paper": "Exam Paper",
    "set_label": "SET",
    "total_questions": "TOTAL QUESTIONS",
    "time_allowed": "TIME ALLOWED",
    "max_marks": "MAXIMUM MARKS",
    "subject_label": "SUBJECT",
    "subjects_label": "SUBJECTS",
    "instructions_label": "Candidate Instructions",
    "student_name": "STUDENT NAME",
    "roll_no": "ROLL / ADMISSION ID",
    "exam_date": "EXAMINATION DATE",
    "invigilator_sig": "INVIGILATOR SIGNATURE",
    "section_a_title": "Section A — Multiple Choice Questions",
    "section_b_title": "Section B — Very Short Answer Questions",
    "section_c_title": "Section C — Short Answer Questions",
    "section_d_title": "Section D — Long Answer Questions",
    "section_e_title": "Section E — Case Study & Map Work",
    "answer_key_banner": "TEACHER ANSWER KEY & MARKING SCHEME",
    "model_answer": "Model Answer",
    "case_study_label": "CASE STUDY / COMPREHENSION PASSAGE",
    "end_of_paper": "END OF QUESTION PAPER • DO NOT WRITE BEYOND THIS LINE",
    "end_of_answer_key": "END OF ANSWER KEY • VERIFIED MARKING SCHEME",
    "mark_singular": "Mark",
    "mark_plural": "Marks",
    "minutes": "MIN",
}

_REGIONAL_HEADERS: Dict[str, Dict[str, str]] = {
    "gu": {
        "exam_paper": "પરીક્ષા પ્રશ્નપત્ર",
        "set_label": "સેટ",
        "total_questions": "કુલ પ્રશ્નો",
        "time_allowed": "સમય",
        "max_marks": "કુલ ગુણ",
        "subject_label": "વિષય",
        "subjects_label": "વિષયો",
        "instructions_label": "ઉમેદવાર માટે સૂચનાઓ",
        "student_name": "વિદ્યાર્થીનું નામ",
        "roll_no": "રોલ નંબર",
        "exam_date": "પરીક્ષા તારીખ",
        "invigilator_sig": "નિરીક્ષકની સહી",
        "section_a_title": "વિભાગ A — બહુવિકલ્પીય પ્રશ્નો",
        "section_b_title": "વિભાગ B — અતિ ટૂંકા ઉત્તરવાળા પ્રશ્નો",
        "section_c_title": "વિભાગ C — ટૂંકા ઉત્તરવાળા પ્રશ્નો",
        "section_d_title": "વિભાગ D — લાંબા ઉત્તરવાળા પ્રશ્નો",
        "section_e_title": "વિભાગ E — કેસ સ્ટડી અને નકશા કાર્ય",
        "answer_key_banner": "શિક્ષક ઉત્તરવહી અને ગુણાંકન યોજના",
        "model_answer": "આદર્શ ઉત્તર",
        "case_study_label": "કેસ સ્ટડી / ગદ્યાંશ",
        "end_of_paper": "પ્રશ્નપત્ર સમાપ્ત",
        "end_of_answer_key": "ઉત્તરવહી સમાપ્ત",
        "mark_singular": "ગુણ",
        "mark_plural": "ગુણ",
        "minutes": "મિનિટ",
    },
    "hi": {
        "exam_paper": "परीक्षा प्रश्नपत्र",
        "set_label": "सेट",
        "total_questions": "कुल प्रश्न",
        "time_allowed": "निर्धारित समय",
        "max_marks": "अधिकतम अंक",
        "subject_label": "विषय",
        "subjects_label": "विषय",
        "instructions_label": "परीक्षार्थी निर्देश",
        "student_name": "विद्यार्थी का नाम",
        "roll_no": "अनुक्रमांक",
        "exam_date": "परीक्षा तिथि",
        "invigilator_sig": "निरीक्षक हस्ताक्षर",
        "section_a_title": "खण्ड A — बहुविकल्पीय प्रश्न",
        "section_b_title": "खण्ड B — अति लघु उत्तरीय प्रश्न",
        "section_c_title": "खण्ड C — लघु उत्तरीय प्रश्न",
        "section_d_title": "खण्ड D — दीर्घ उत्तरीय प्रश्न",
        "section_e_title": "खण्ड E — केस स्टडी एवं मानचित्र कार्य",
        "answer_key_banner": "शिक्षक उत्तर कुंजी एवं अंक योजना",
        "model_answer": "आदर्श उत्तर",
        "case_study_label": "केस स्टडी / गद्यांश",
        "end_of_paper": "प्रश्नपत्र समाप्त",
        "end_of_answer_key": "उत्तर कुंजी समाप्त",
        "mark_singular": "अंक",
        "mark_plural": "अंक",
        "minutes": "मिनट",
    },
    "sa": {
        "exam_paper": "परीक्षा प्रश्नपत्रम्",
        "set_label": "समुच्चयः",
        "total_questions": "कुलप्रश्नाः",
        "time_allowed": "समयः",
        "max_marks": "पूर्णांकाः",
        "subject_label": "विषयः",
        "subjects_label": "विषयाः",
        "instructions_label": "सामान्यनिर्देशाः",
        "student_name": "छात्रनाम",
        "roll_no": "अनुक्रमांकः",
        "exam_date": "दिनांकः",
        "invigilator_sig": "निरीक्षकहस्ताक्षरः",
        "section_a_title": "खण्डः A — बहुविकल्पीयाः प्रश्नाः",
        "section_b_title": "खण्डः B — अतिलघूत्तरीयाः प्रश्नाः",
        "section_c_title": "खण्डः C — लघूत्तरीयाः प्रश्नाः",
        "section_d_title": "खण्डः D — दीर्घोत्तरीयाः प्रश्नाः",
        "section_e_title": "खण्डः E — अपठितावबोधनम्",
        "answer_key_banner": "उत्तरकुञ्जिका एवं अंकयोजना",
        "model_answer": "आदर्शोत्तरम्",
        "case_study_label": "अनुच्छेदः / गद्यांशः",
        "end_of_paper": "प्रश्नपत्रं समाप्तम्",
        "end_of_answer_key": "उत्तरकुञ्जिका समाप्ता",
        "mark_singular": "अंकः",
        "mark_plural": "अंकाः",
        "minutes": "निमेषाः",
    },
    "mr": {
        "exam_paper": "परीक्षा प्रश्नपत्रिका",
        "set_label": "संच",
        "total_questions": "एकूण प्रश्न",
        "time_allowed": "वेळ",
        "max_marks": "एकूण गुण",
        "subject_label": "विषय",
        "subjects_label": "विषय",
        "instructions_label": "विद्यार्थ्यांसाठी सूचना",
        "student_name": "विद्यार्थ्याचे नाव",
        "roll_no": "बैठक क्रमांक",
        "exam_date": "परीक्षा दिनांक",
        "invigilator_sig": "पर्यवेक्षक स्वाक्षरी",
        "section_a_title": "विभाग A — बहुपर्यायी प्रश्न",
        "section_b_title": "विभाग B — अतिलघूत्तरी प्रश्न",
        "section_c_title": "विभाग C — लघूत्तरी प्रश्न",
        "section_d_title": "विभाग D — दीर्घोत्तरी प्रश्न",
        "section_e_title": "विभाग E — केस स्टडी व नकाशा कार्य",
        "answer_key_banner": "शिक्षक उत्तरसूची व गुणयोजना",
        "model_answer": "आदर्श उत्तर",
        "case_study_label": "केस स्टडी / उतारा",
        "end_of_paper": "प्रश्नपत्रिका समाप्त",
        "end_of_answer_key": "उत्तरसूची समाप्त",
        "mark_singular": "गुण",
        "mark_plural": "गुण",
        "minutes": "मिनिटे",
    },
    "ur": {
        "exam_paper": "امتحانی پرچہ",
        "set_label": "سیٹ",
        "total_questions": "کل سوالات",
        "time_allowed": "مقررہ وقت",
        "max_marks": "کل نمبر",
        "subject_label": "مضمون",
        "subjects_label": "مضامین",
        "instructions_label": "امیدوار کے لیے ہدایات",
        "student_name": "طالب علم کا نام",
        "roll_no": "رول نمبر",
        "exam_date": "تاریخ امتحان",
        "invigilator_sig": "نگران کے دستخط",
        "section_a_title": "حصہ A — کثیر الانتخابی سوالات",
        "section_b_title": "حصہ B — مختصر ترین سوالات",
        "section_c_title": "حصہ C — مختصر سوالات",
        "section_d_title": "حصہ D — تفصیلی سوالات",
        "section_e_title": "حصہ E — مطالعہ عبارت اور نقشہ",
        "answer_key_banner": "اساتذہ کے لیے جوابی کلید",
        "model_answer": "مثالی جواب",
        "case_study_label": "مطالعہ عبارت",
        "end_of_paper": "پرچہ ختم",
        "end_of_answer_key": "جوابی کلید ختم",
        "mark_singular": "نمبر",
        "mark_plural": "نمبر",
        "minutes": "منٹ",
    },
    "bn": {
        "exam_paper": "পরীক্ষার প্রশ্নপত্র",
        "set_label": "সেট",
        "total_questions": "মোট প্রশ্ন",
        "time_allowed": "সময়",
        "max_marks": "পূর্ণমান",
        "subject_label": "বিষয়",
        "subjects_label": "বিষয়সমূহ",
        "instructions_label": "পরীক্ষার্থীদের জন্য নির্দেশাবলী",
        "student_name": "শিক্ষার্থীর নাম",
        "roll_no": "রোল নম্বর",
        "exam_date": "পরীক্ষার তারিখ",
        "invigilator_sig": "পরিদর্শকের স্বাক্ষর",
        "section_a_title": "বিভাগ A — বহুনির্বাচনী প্রশ্ন",
        "section_b_title": "বিভাগ B — অতি সংক্ষিপ্ত প্রশ্ন",
        "section_c_title": "বিভাগ C — সংক্ষিপ্ত প্রশ্ন",
        "section_d_title": "বিভাগ D — রচনামূলক প্রশ্ন",
        "section_e_title": "বিভাগ E — অনুচ্ছেদ ও মানচিত্র",
        "answer_key_banner": "শিক্ষক উত্তরপত্র ও নম্বর বিভাজন",
        "model_answer": "আদর্শ উত্তর",
        "case_study_label": "অনুচ্ছেদ / কেস স্টাডি",
        "end_of_paper": "প্রশ্নপত্র সমাপ্ত",
        "end_of_answer_key": "উত্তরপত্র সমাপ্ত",
        "mark_singular": "নম্বর",
        "mark_plural": "নম্বর",
        "minutes": "মিনিট",
    },
}


# ---------------------------------------------------------------------------
# Normalization & Helper Functions
# ---------------------------------------------------------------------------

def normalize_language_code(value: Any, *, default: str = "en") -> str:
    """Normalize a language code or full name (e.g. 'Gujarati' -> 'gu')."""
    if not value:
        return default
    raw = str(value).strip().lower()
    if raw in SUPPORTED_LANGUAGES:
        return raw
    for code, meta in SUPPORTED_LANGUAGES.items():
        if raw == meta["label"].lower() or raw == meta["native_label"].lower():
            return code
    return default


def get_language_meta(code: str) -> Dict[str, Any]:
    norm = normalize_language_code(code)
    return dict(SUPPORTED_LANGUAGES.get(norm, SUPPORTED_LANGUAGES["en"]))


def is_rtl_language(code: str) -> bool:
    return bool(get_language_meta(code).get("rtl", False))


def format_exam_medium_label(primary_lang: Optional[str]) -> str:
    """Format certificate/header medium label, e.g. 'GUJARATI & ENGLISH' or 'ENGLISH'."""
    code = normalize_language_code(primary_lang, default="en")
    if code == "en":
        return "ENGLISH"
    return f"{get_language_meta(code)['label'].upper()} & ENGLISH"


def strip_non_prose_for_detection(text: str) -> str:
    """Remove code blocks, LaTeX formulas, URLs, and figure markers before counting scripts."""
    if not text:
        return ""
    cleaned = _NON_PROSE_STRIP_RE.sub(" ", str(text))
    # Strip leftover LaTeX braces and digits (ASCII + Devanagari + Gujarati + Arabic-Indic)
    cleaned = re.sub(r"[{}[\]()^_0-9\u0660-\u0669\u06F0-\u06F9\u0966-\u096F\u0AE6-\u0AEF]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _hint_language_from_metadata(filename_hint: str = "", subject_hint: str = "") -> Optional[str]:
    combined = f"{filename_hint or ''} {subject_hint or ''}".strip()
    if not combined:
        return None
    for pat, code in _FILENAME_HINTS:
        if pat.search(combined):
            return code
    return None


def _disambiguate_shared_script(
    script_name: str,
    prose: str,
    hint_lang: Optional[str],
) -> Tuple[str, bool, List[str], str]:
    """
    Disambiguate Devanagari (hi/sa/mr) or Arabic script (ur/ar/fa).
    Returns (best_lang_code, is_confident, candidate_codes, reason).
    """
    candidates = SHARED_SCRIPT_CANDIDATES[script_name]
    markers = _DEVANAGARI_MARKERS if script_name == "devanagari" else _ARABIC_MARKERS
    words = [w for w in re.split(r"[\s,.;:!?।॥،؟\-/\"'()]+", prose) if w]

    scores: Dict[str, float] = {c: 0.0 for c in candidates}
    for w in words:
        for c in candidates:
            if w in markers[c]:
                scores[c] += 1.0

    if script_name == "devanagari":
        # Unique script markers
        marathi_hits = len(_MARATHI_UNIQUE_CHARS.findall(prose))
        if marathi_hits:
            scores["mr"] += min(12.0, marathi_hits * 2.5)
        visarga_hits = prose.count("ः")
        halant_hits = prose.count("्")
        if len(words) >= 8 and visarga_hits >= max(2, int(len(words) * 0.06)):
            scores["sa"] += visarga_hits * 1.5
        if len(words) >= 8 and halant_hits >= int(len(words) * 0.25):
            scores["sa"] += 2.0
    elif script_name == "arabic":
        urdu_hits = len(_URDU_UNIQUE_CHARS.findall(prose))
        if urdu_hits:
            scores["ur"] += min(15.0, urdu_hits * 2.0)

    # Filename/subject hint gives a strong tie-breaker bonus
    if hint_lang in scores:
        scores[hint_lang] += 4.0

    ranked = sorted(candidates, key=lambda c: scores[c], reverse=True)
    top_lang = ranked[0]
    top_score = scores[top_lang]
    second_score = scores[ranked[1]]

    # Confidence criteria: clear signal AND comfortable margin over runner-up
    if top_score >= 4.0 and (second_score == 0 or top_score >= second_score * 1.6):
        reason = (
            f"Identified as {SUPPORTED_LANGUAGES[top_lang]['label']} via vocabulary/script markers."
        )
        return top_lang, True, [top_lang], reason

    if top_score == 0:
        reason = (
            f"Detected {script_name.title()} script, which is shared by "
            f"{', '.join(SUPPORTED_LANGUAGES[c]['label'] for c in candidates)}."
        )
    else:
        reason = (
            f"{script_name.title()} script could be "
            f"{', '.join(SUPPORTED_LANGUAGES[c]['label'] for c in ranked)} — please confirm."
        )
    return top_lang, False, ranked, reason


# ---------------------------------------------------------------------------
# Public API 1: Analyze PDF / Source Text Languages
# ---------------------------------------------------------------------------

def analyze_text_languages(
    text: str,
    *,
    filename_hint: str = "",
    subject_hint: str = "",
    translation_threshold: float = LANGUAGE_DEFAULT_TRANSLATION_THRESHOLD,
) -> Dict[str, Any]:
    """
    Analyze language composition of extracted PDF or bank text.

    Returns a JSON-serializable report ready for Stage 01 display & Stage 02 selector:
    - breakdown: [{code, label, native_label, script, percent, confident}]
    - default_language: str
    - ambiguous_groups: [{script, candidates, reason}]
    - selectable_options: [{code, label, native_label, percent, reason, rtl}]
    - non_primary_percent: float
    - translation_heavy: bool
    - translation_threshold: float
    - total_letters_analyzed: int
    """
    prose = strip_non_prose_for_detection(text)
    hint_lang = _hint_language_from_metadata(filename_hint, subject_hint)

    counts: Dict[str, int] = {}
    for script_name, pat in SCRIPT_RANGES:
        cnt = len(pat.findall(prose))
        if cnt > 0:
            counts[script_name] = cnt

    total = sum(counts.values())
    if total == 0:
        fallback = hint_lang or "en"
        meta = get_language_meta(fallback)
        return {
            "breakdown": [
                {
                    "code": meta["code"],
                    "label": meta["label"],
                    "native_label": meta["native_label"],
                    "script": meta["script"],
                    "percent": 100.0,
                    "confident": bool(hint_lang),
                }
            ],
            "default_language": meta["code"],
            "ambiguous_groups": [],
            "selectable_options": _build_selectable_options(
                [{"code": meta["code"], "percent": 100.0, "confident": bool(hint_lang)}],
                default_code=meta["code"],
                ambiguous_groups=[],
            ),
            "non_primary_percent": 0.0,
            "translation_heavy": False,
            "translation_threshold": float(translation_threshold),
            "total_letters_analyzed": 0,
        }

    # Filter negligible noise (< 1.5%) unless it's the only script
    raw_items: List[Dict[str, Any]] = []
    ambiguous_groups: List[Dict[str, Any]] = []

    kept_scripts = {
        s: c for s, c in counts.items() if (c / total) * 100.0 >= 1.5 or len(counts) == 1
    }
    if not kept_scripts:
        top_script = max(counts, key=lambda k: counts[k])
        kept_scripts = {top_script: counts[top_script]}

    kept_total = sum(kept_scripts.values())
    for script_name, cnt in sorted(kept_scripts.items(), key=lambda kv: kv[1], reverse=True):
        pct = round((cnt / kept_total) * 100.0, 1)
        if script_name in SHARED_SCRIPT_CANDIDATES:
            lang_code, confident, candidates, reason = _disambiguate_shared_script(
                script_name, prose, hint_lang
            )
            if not confident:
                ambiguous_groups.append(
                    {
                        "script": script_name,
                        "percent": pct,
                        "candidates": [
                            {
                                "code": c,
                                "label": SUPPORTED_LANGUAGES[c]["label"],
                                "native_label": SUPPORTED_LANGUAGES[c]["native_label"],
                            }
                            for c in candidates
                        ],
                        "reason": reason,
                    }
                )
        else:
            lang_code = SCRIPT_TO_SINGLE_LANG.get(script_name, "en")
            confident = True

        meta = get_language_meta(lang_code)
        raw_items.append(
            {
                "code": meta["code"],
                "label": meta["label"],
                "native_label": meta["native_label"],
                "script": script_name,
                "percent": pct,
                "confident": confident,
            }
        )

    # Normalize rounded percentages so they sum to exactly 100.0
    if raw_items:
        diff = round(100.0 - sum(i["percent"] for i in raw_items), 1)
        raw_items[0]["percent"] = round(raw_items[0]["percent"] + diff, 1)

    default_lang = raw_items[0]["code"] if raw_items else "en"
    non_primary_pct = round(max(0.0, 100.0 - (raw_items[0]["percent"] if raw_items else 100.0)), 1)

    return {
        "breakdown": raw_items,
        "default_language": default_lang,
        "ambiguous_groups": ambiguous_groups,
        "selectable_options": _build_selectable_options(
            raw_items,
            default_code=default_lang,
            ambiguous_groups=ambiguous_groups,
        ),
        "non_primary_percent": non_primary_pct,
        "translation_heavy": non_primary_pct >= translation_threshold,
        "translation_threshold": float(translation_threshold),
        "total_letters_analyzed": total,
    }


def _build_selectable_options(
    breakdown: List[Dict[str, Any]],
    *,
    default_code: str,
    ambiguous_groups: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    Build Stage 02 dropdown options:
    - Detected languages (most content first)
    - Possible candidate languages if any shared script is ambiguous
    - English (always included even if 0% in source PDF)
    """
    seen: set[str] = set()
    options: List[Dict[str, Any]] = []

    def _add(code: str, percent: float, reason: str) -> None:
        if code in seen or code not in SUPPORTED_LANGUAGES:
            return
        seen.add(code)
        meta = SUPPORTED_LANGUAGES[code]
        options.append(
            {
                "code": meta["code"],
                "label": meta["label"],
                "native_label": meta["native_label"],
                "percent": percent,
                "reason": reason,
                "rtl": meta["rtl"],
            }
        )

    for item in breakdown:
        code = item["code"]
        pct = float(item.get("percent", 0.0))
        if code == default_code:
            reason = "most_content"
        else:
            reason = "detected"
        _add(code, pct, reason)

    for group in ambiguous_groups:
        g_pct = float(group.get("percent", 0.0))
        for cand in group.get("candidates", []):
            _add(cand["code"], g_pct, "possible_match")

    _add("en", 0.0, "always_available")
    return options


def compute_translation_stats(
    language_report: Optional[Dict[str, Any]],
    chosen_language: str,
    *,
    threshold: float = LANGUAGE_DEFAULT_TRANSLATION_THRESHOLD,
) -> Dict[str, Any]:
    """Compute how much of the source content must be translated for a teacher's chosen language."""
    chosen = normalize_language_code(chosen_language, default="en")
    breakdown = (language_report or {}).get("breakdown") or []
    matching_pct = sum(float(i.get("percent", 0.0)) for i in breakdown if i.get("code") == chosen)
    non_selected_pct = round(max(0.0, 100.0 - matching_pct), 1)
    return {
        "chosen_language": chosen,
        "matching_percent": round(matching_pct, 1),
        "needs_translation_percent": non_selected_pct,
        "translation_heavy": non_selected_pct >= threshold,
        "requires_translation": non_selected_pct >= 5.0,
    }


# ---------------------------------------------------------------------------
# Public API 2: Per-Answer Language Detection (Phase 5 Auto-Grading)
# ---------------------------------------------------------------------------

def detect_answer_language(text: str, *, fallback_lang: str = "en") -> str:
    """
    Detect a student answer's language for language-aware auto-grading & feedback.
    Returns a language code (or 'hinglish' / 'gujlish' for Romanized Indic answers).
    Pure numeric/symbolic answers return `fallback_lang`.
    """
    prose = strip_non_prose_for_detection(text)
    if not prose:
        return normalize_language_code(fallback_lang, default="en")

    report = analyze_text_languages(prose)
    if report["total_letters_analyzed"] < 3:
        return normalize_language_code(fallback_lang, default="en")

    top = report["breakdown"][0]
    if top["code"] == "en":
        words = set(re.findall(r"[a-z]+", prose.lower()))
        hi_hits = len(words & _HINGLISH_WORDS)
        gu_hits = len(words & _GUJLISH_WORDS)
        if gu_hits >= 2 and gu_hits >= hi_hits:
            return "gujlish"
        if hi_hits >= 2:
            return "hinglish"
    return str(top["code"])


# ---------------------------------------------------------------------------
# Public API 3: Post-Generation Script Purity & Bilingual Drift Validator
# ---------------------------------------------------------------------------

def _check_field_language(field_name: str, text: Any, expected_lang: str) -> List[Dict[str, str]]:
    """Verify a single text field matches `expected_lang` without foreign script or prose drift."""
    issues: List[Dict[str, str]] = []
    if text is None:
        return issues
    raw = str(text).strip()
    if not raw:
        return issues

    prose = strip_non_prose_for_detection(raw)
    if not prose:
        # Pure math/number/formula field — valid in every language
        return issues

    expected_meta = get_language_meta(expected_lang)
    expected_script = expected_meta["script"]

    # 1. Detect unintended foreign regional scripts
    script_counts: Dict[str, int] = {}
    for script_name, pat in SCRIPT_RANGES:
        cnt = len(pat.findall(prose))
        if cnt > 0:
            script_counts[script_name] = cnt

    for script_name, cnt in script_counts.items():
        if script_name == "latin" or script_name == expected_script:
            continue
        if cnt >= 2:
            issues.append(
                {
                    "field": field_name,
                    "code": "foreign_regional_script",
                    "detail": (
                        f"Found {cnt} {script_name} characters inside '{field_name}' "
                        f"expected to be {expected_meta['label']}."
                    ),
                }
            )

    # 2. If expected language is non-English, detect English prose drift (e.g. Q7/Q8/Q11/Q12 leak)
    if expected_lang != "en":
        target_cnt = script_counts.get(expected_script, 0)
        latin_words = [
            w for w in re.findall(r"[A-Za-z]+", prose.lower()) if w not in _ALLOWED_SYMBOLIC_TOKENS
        ]
        english_prose_hits = [w for w in latin_words if w in _ENGLISH_PROSE_WORDS]

        if target_cnt == 0 and len(english_prose_hits) >= 2:
            issues.append(
                {
                    "field": field_name,
                    "code": "wrong_language_english_drift",
                    "detail": (
                        f"'{field_name}' appears to be written in English instead of "
                        f"{expected_meta['label']}."
                    ),
                }
            )
        elif target_cnt > 0 and len(english_prose_hits) >= 4 and len(english_prose_hits) * 4 >= target_cnt:
            issues.append(
                {
                    "field": field_name,
                    "code": "mixed_english_prose",
                    "detail": (
                        f"'{field_name}' mixes English prose with {expected_meta['label']}."
                    ),
                }
            )

    return issues


def validate_question_language(
    question: Dict[str, Any],
    primary_lang: str,
    *,
    require_english_companion: bool = True,
) -> List[Dict[str, str]]:
    """
    Validate a generated question dict against the teacher's chosen `primary_lang`.

    Checks:
    - Primary `question_text`, `options`, `correct_answer` stay strictly in `primary_lang`.
    - When `primary_lang != 'en'` and `require_english_companion=True`, validates
      `question_text_en`, `options_en`, `correct_answer_en` exist and stay in English.
    """
    norm_primary = normalize_language_code(primary_lang, default="en")
    issues: List[Dict[str, str]] = []

    issues.extend(_check_field_language("question_text", question.get("question_text"), norm_primary))
    issues.extend(_check_field_language("correct_answer", question.get("correct_answer"), norm_primary))

    opts = question.get("options")
    if isinstance(opts, dict):
        for k, v in opts.items():
            issues.extend(_check_field_language(f"options.{k}", v, norm_primary))

    if norm_primary != "en" and require_english_companion:
        q_en = str(question.get("question_text_en") or "").strip()
        if not q_en:
            issues.append(
                {
                    "field": "question_text_en",
                    "code": "missing_english_companion",
                    "detail": "Missing English translation ('question_text_en') for bilingual paper.",
                }
            )
        else:
            issues.extend(_check_field_language("question_text_en", q_en, "en"))

        ca_en = question.get("correct_answer_en")
        if ca_en is not None and str(ca_en).strip():
            issues.extend(_check_field_language("correct_answer_en", ca_en, "en"))

        opts_en = question.get("options_en")
        if isinstance(opts, dict) and opts:
            if not isinstance(opts_en, dict) or set(opts_en.keys()) != set(opts.keys()):
                issues.append(
                    {
                        "field": "options_en",
                        "code": "missing_english_options",
                        "detail": "Missing or mismatched English MCQ options ('options_en').",
                    }
                )
            else:
                for k, v in opts_en.items():
                    issues.extend(_check_field_language(f"options_en.{k}", v, "en"))

    return issues


# ---------------------------------------------------------------------------
# Public API 4: Bilingual Static Paper Headers
# ---------------------------------------------------------------------------

def get_bilingual_header_labels(primary_lang: Optional[str]) -> Dict[str, Any]:
    """
    Return static header/section/instruction labels for English-only or bilingual papers.
    Each key returns either `"English"` (when `primary_lang == 'en'`) or
    `{"en": ..., "primary": ..., "combined": "English / <Primary>"}`.
    """
    code = normalize_language_code(primary_lang, default="en")
    reg = _REGIONAL_HEADERS.get(code) if code != "en" else None
    meta = get_language_meta(code)

    labels: Dict[str, Any] = {
        "primary_language": code,
        "primary_label": meta["label"],
        "primary_native_label": meta["native_label"],
        "bilingual": bool(reg),
        "rtl": bool(meta["rtl"]),
        "exam_medium": format_exam_medium_label(code),
    }

    for key, en_val in _BASE_EN_HEADERS.items():
        if reg and key in reg:
            labels[key] = {
                "en": en_val,
                "primary": reg[key],
                "combined": f"{en_val} / {reg[key]}",
            }
        else:
            labels[key] = {
                "en": en_val,
                "primary": en_val,
                "combined": en_val,
            }
    return labels
