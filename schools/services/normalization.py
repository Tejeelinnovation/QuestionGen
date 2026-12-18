"""
Academic Class and Division Normalization Service.

Provides deterministic parsing and normalization of class standards and
divisions (e.g. Standard 6, Std 6, 6th, VI -> canonical Standard 6).
Keeps normalization behind a clean service boundary so intelligent or ML-based
components can be integrated in the future without altering API contracts.
"""

from __future__ import annotations

import re
from typing import NamedTuple


class ParsedClassAssignment(NamedTuple):
    standard: int | None
    section: str | None
    canonical_name: str | None


class ParsedCohort(NamedTuple):
    level_type: str
    standard: int | None
    program: str
    academic_term: str
    section: str
    custom_label: str = ""
    canonical_name: str = ""


class AcademicClassNormalizer:
    """
    Deterministic normalizer for school standards, college programs/semesters,
    coaching batches, and custom cohorts.
    """

    COACHING_KEYWORDS = (
        "jee", "neet", "gate", "upsc", "cuet", "cat", "clat", "ca ", "ca-",
        "foundation", "olympiad", "ntse", "nda", "cds", "ssc", "ibps", "banking",
        "cet", "mht-cet", "kcet", "gujcet", "bitsat", "sat", "gre", "gmat",
    )

    COLLEGE_TERM_PATTERN = re.compile(
        r"\b(sem(?:ester)?\s*[-:]?\s*[1-9]|year\s*[-:]?\s*[1-6]|[1-6](?:st|nd|rd|th)\s*year|fy|sy|ty|final\s*year|ug|pg)\b",
        re.IGNORECASE,
    )
    COLLEGE_DEGREE_PATTERN = re.compile(
        r"\b(b\.?\s*tech|b\.?\s*e\b|m\.?\s*tech|b\.?\s*sc|m\.?\s*sc|b\.?\s*com|m\.?\s*com|b\.?\s*a\b|m\.?\s*a\b|bba|mba|bca|mca|b\.?\s*pharm|m\.?\s*pharm|mbbs|bds|llb|llm|diploma|polytechnic|phd)\b",
        re.IGNORECASE,
    )

    ROMAN_TO_INT: dict[str, int] = {
        "I": 1,
        "II": 2,
        "III": 3,
        "IV": 4,
        "V": 5,
        "VI": 6,
        "VII": 7,
        "VIII": 8,
        "IX": 9,
        "X": 10,
        "XI": 11,
        "XII": 12,
    }

    # Ordinal mappings
    ORDINAL_SUFFIX_PATTERN = re.compile(r"^(\d+)(?:st|nd|rd|th)?$", re.IGNORECASE)

    # Prefix stripping pattern
    PREFIX_PATTERN = re.compile(
        r"^(?:standard|std\.?|class|grade)\s*[-:]?\s*", re.IGNORECASE
    )

    # Division extraction pattern
    DIVISION_CLEAN_PATTERN = re.compile(
        r"^(?:section|sec\.?|division|div\.?)?\s*([a-zA-Z])$", re.IGNORECASE
    )

    @classmethod
    def normalize_standard(cls, raw_standard: str | int | float | None) -> int | None:
        """
        Normalizes any standard representation into a canonical integer (1-12).

        Examples:
            'Standard 6' -> 6
            'Std 6'      -> 6
            '6th'        -> 6
            'VI'         -> 6
            'Class 10'   -> 10
            'X'          -> 10
            10           -> 10
        """
        if raw_standard is None:
            return None

        # Convert float from excel (e.g. 10.0 -> 10)
        if isinstance(raw_standard, (int, float)):
            try:
                int_val = int(raw_standard)
                if 1 <= int_val <= 12:
                    return int_val
            except (ValueError, OverflowError):
                return None

        text = str(raw_standard).strip()
        if not text:
            return None

        # Strip common prefixes like 'Standard ', 'Std. ', 'Class '
        cleaned = cls.PREFIX_PATTERN.sub("", text).strip()

        # Check Roman numerals
        upper_cleaned = cleaned.upper()
        if upper_cleaned in cls.ROMAN_TO_INT:
            return cls.ROMAN_TO_INT[upper_cleaned]

        # Check digits or ordinals (e.g. '6th', '10', '1st')
        m = cls.ORDINAL_SUFFIX_PATTERN.match(cleaned)
        if m:
            try:
                val = int(m.group(1))
                if 1 <= val <= 12:
                    return val
            except ValueError:
                pass

        # Try to find any stand-alone integer in the text
        int_match = re.search(r"\b([1-9]|1[0-2])\b", text)
        if int_match:
            return int(int_match.group(1))

        # Also check if original unstripped text was Roman numeral
        upper_text = text.upper()
        if upper_text in cls.ROMAN_TO_INT:
            return cls.ROMAN_TO_INT[upper_text]

        return None

    @classmethod
    def normalize_division(cls, raw_division: str | None) -> str | None:
        """
        Normalizes a section / division string to a single uppercase character (e.g. 'A', 'B').

        Examples:
            'A'            -> 'A'
            'section a'    -> 'A'
            'Division B'   -> 'B'
            'b'            -> 'B'
        """
        if not raw_division:
            return None

        text = str(raw_division).strip()
        if not text:
            return None

        m = cls.DIVISION_CLEAN_PATTERN.match(text)
        if m:
            return m.group(1).upper()

        # If it's a single letter anywhere in the string
        single_letter_match = re.search(r"\b([a-zA-Z])\b", text)
        if single_letter_match:
            return single_letter_match.group(1).upper()

        # Just take the first valid alphabetical char if len is 1
        cleaned_chars = [c.upper() for c in text if c.isalpha()]
        if len(cleaned_chars) == 1:
            return cleaned_chars[0]

        return None

    @classmethod
    def normalize_batch_or_division(cls, raw_division: str | None) -> str | None:
        """
        Normalizes a section or batch code.
        Single letters normalize via normalize_division ('Section A' -> 'A').
        Multi-char batch codes (e.g. 'Batch-1', 'CSE-A', 'Morning') are preserved up to 20 chars.
        """
        if not raw_division:
            return None
        text = str(raw_division).strip()
        if not text:
            return None
        single = cls.normalize_division(text)
        if single:
            return single
        cleaned = re.sub(r"^(?:section|sec\.?|division|div\.?)\s*[-:]?\s*", "", text, flags=re.IGNORECASE).strip()
        val = (cleaned or text)[:20]
        return val.upper() if len(val) <= 3 else val

    @classmethod
    def normalize_cohort(
        cls,
        raw_level: str | int | float | None,
        raw_division: str | None = None,
    ) -> ParsedCohort | None:
        """
        Normalizes a class/program/batch value into a structured cohort:
          - School standard 1-12 -> level_type='SCHOOL', standard=10, section='A'
          - College degree/term  -> level_type='COLLEGE', program='B.Tech CSE', academic_term='Sem 3'
          - Coaching exam/batch  -> level_type='COACHING', program='JEE', academic_term='2026 Target'
          - Any other non-empty  -> level_type='CUSTOM', custom_label=<raw_level>
        """
        if raw_level is None:
            return None
        text = str(raw_level).strip()
        if not text:
            return None

        division = cls.normalize_batch_or_division(raw_division) or "A"

        # 1. Try School Standard 1-12 ONLY when text is an explicit school standard representation
        # (so custom labels like 'Music Level 2' or 'B.Tech Sem 3' are not misclassified as Class 2/3)
        has_college_hint = bool(cls.COLLEGE_DEGREE_PATTERN.search(text) or cls.COLLEGE_TERM_PATTERN.search(text))
        lower_text = text.lower()
        has_coaching_hint = any(k in lower_text for k in cls.COACHING_KEYWORDS)
        looks_like_school_std = isinstance(raw_level, (int, float)) or bool(
            re.match(
                r"^(?:(?:standard|std\.?|class|grade)\s*[-:]?\s*)?(?:(?:[1-9]|1[0-2])(?:st|nd|rd|th)?|i|ii|iii|iv|v|vi|vii|viii|ix|x|xi|xii)$",
                text,
                re.IGNORECASE,
            )
        )

        if looks_like_school_std and not has_college_hint and not has_coaching_hint:
            std = cls.normalize_standard(raw_level)
            if std is not None:
                return ParsedCohort(
                    level_type="SCHOOL",
                    standard=std,
                    program="",
                    academic_term="",
                    section=division,
                    canonical_name=f"Class {std}-{division}",
                )

        # Normalize separators ("—", "–", "|", "/") to "-" for splitting program & term
        norm_sep = re.sub(r"\s*[—–|]\s*", " - ", text)
        parts = [p.strip() for p in re.split(r"\s+-\s+", norm_sep, maxsplit=1) if p.strip()]

        if has_coaching_hint:
            program = parts[0] if parts else text
            term = parts[1] if len(parts) > 1 else ""
            if not term and " " in program:
                # Try extracting known coaching keyword as program and remainder as term
                for kw in cls.COACHING_KEYWORDS:
                    m = re.match(rf"^({re.escape(kw.strip())}\b[^,-]*)\s+(.+)$", program, re.IGNORECASE)
                    if m:
                        program = m.group(1).strip()
                        term = m.group(2).strip()
                        break
            base = f"{program} - {term}" if term else program
            return ParsedCohort(
                level_type="COACHING",
                standard=None,
                program=program[:120],
                academic_term=term[:60],
                section=division,
                canonical_name=f"{base} ({division})",
            )

        if has_college_hint:
            if len(parts) > 1:
                program, term = parts[0], parts[1]
            else:
                m_term = cls.COLLEGE_TERM_PATTERN.search(text)
                if m_term:
                    term = m_term.group(0).strip()
                    program = (text[:m_term.start()] + " " + text[m_term.end():]).strip(" -,:;")
                    if not program:
                        program = "College Program"
                else:
                    program, term = text, ""
            base = f"{program} - {term}" if term else program
            return ParsedCohort(
                level_type="COLLEGE",
                standard=None,
                program=program[:120],
                academic_term=term[:60],
                section=division,
                canonical_name=f"{base} ({division})",
            )

        # Fallback: Custom cohort label
        return ParsedCohort(
            level_type="CUSTOM",
            standard=None,
            program=text[:120],
            academic_term="",
            section=division,
            custom_label=text[:160],
            canonical_name=f"{text[:160]} ({division})",
        )

    @classmethod
    def parse_class_teacher_assignment(
        cls, raw_value: str | None
    ) -> ParsedClassAssignment:
        """
        Parses a teacher's 'Class Teacher' field into standard and division.

        Handles compound strings such as:
            'Standard 6 — A'
            'Std 6 - A'
            'Class 10 A'
            '10-A'
            'VI - A'
            '6th - B'
            'None' / '' -> (None, None, None)
        """
        if not raw_value:
            return ParsedClassAssignment(None, None, None)

        text = str(raw_value).strip()
        # Ignore empty / not applicable tokens
        if not text or text.lower() in {"na", "n/a", "none", "nil", "-", "no", "not assigned"}:
            return ParsedClassAssignment(None, None, None)

        # Normalize unicode dashes (em-dash, en-dash, hyphens)
        normalized_text = re.sub(r"[—–−]", "-", text)

        # Pattern 1: Delimited with dash, e.g. "Standard 6 - A", "10-A", "VI - B"
        if "-" in normalized_text:
            parts = normalized_text.split("-", 1)
            standard = cls.normalize_standard(parts[0].strip())
            division = cls.normalize_division(parts[1].strip())
            if standard and division:
                return ParsedClassAssignment(
                    standard=standard,
                    section=division,
                    canonical_name=f"Class {standard}-{division}",
                )

        # Pattern 2: Regex for standard followed by single division letter:
        # e.g. "Class 10 A", "Std 6 A", "10A", "VI A", "6th B"
        compound_regex = re.compile(
            r"^(?:standard|std\.?|class|grade)?\s*([0-9]{1,2}|[ivxlcdmIVXLCDM]+)(?:st|nd|rd|th)?\s*[-:\s/]?\s*(?:section|sec\.?|division|div\.?)?\s*([a-zA-Z])$",
            re.IGNORECASE,
        )
        m = compound_regex.match(normalized_text)
        if m:
            standard = cls.normalize_standard(m.group(1))
            division = cls.normalize_division(m.group(2))
            if standard and division:
                return ParsedClassAssignment(
                    standard=standard,
                    section=division,
                    canonical_name=f"Class {standard}-{division}",
                )

        # Fallback: Attempt to extract standard and division separately
        tokens = normalized_text.split()
        if len(tokens) >= 2:
            # Check if last token is division
            division = cls.normalize_division(tokens[-1])
            standard = cls.normalize_standard(" ".join(tokens[:-1]))
            if standard and division:
                return ParsedClassAssignment(
                    standard=standard,
                    section=division,
                    canonical_name=f"Class {standard}-{division}",
                )

        return ParsedClassAssignment(None, None, None)
