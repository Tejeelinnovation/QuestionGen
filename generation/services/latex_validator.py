"""
generation/services/latex_validator.py

Zero-dependency, low-RAM deterministic sanitizer and syntax validator for
LLM-generated academic LaTeX text (English, Gujarati, Hindi, Sanskrit, Urdu, etc.).

Designed to run both:
1. Immediately after Gemini JSON decoding (before saving to DB).
2. Safely inside PDF/DOCX export so previously saved questions also render cleanly.
"""

from __future__ import annotations

import re
from typing import List, Tuple

# Unicode blocks for Indic & RTL regional scripts that should never be swallowed
# inside raw $...$ math delimiters (outside \text{...}).
REGIONAL_SCRIPT_RE = re.compile(
    r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF"  # Arabic / Urdu
    r"\u0900-\u097F"  # Devanagari (Hindi / Sanskrit / Marathi)
    r"\u0980-\u09FF"  # Bengali
    r"\u0A80-\u0AFF"  # Gujarati
    r"\u0B80-\u0BFF"  # Tamil
    r"\u0C00-\u0C7F"  # Telugu
    r"\u0C80-\u0CFF"  # Kannada
    r"\u0D00-\u0D7F]+"  # Malayalam
)

REGIONAL_CHAR_CLS = (
    r"\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF"
    r"\u0900-\u097F\u0980-\u09FF\u0A80-\u0AFF"
    r"\u0B80-\u0BFF\u0C00-\u0C7F\u0C80-\u0CFF\u0D00-\u0D7F"
)

# Suffixes of valid LaTeX commands starting with \n (matched AFTER `\n`).
_VALID_N_COMMAND_SUFFIXES = (
    r"eq|e|u|abla|otin|ot|eg|atural|orm|subset|subseteq|"
    r"leftarrow|rightarrow|Leftarrow|Rightarrow|leftrightarrow|"
    r"exists|parallel|mid|geq|leq|gtr|less|i|warrow|earrow|"
    r"onumber|otag|ewline|ormalsize|oindent|ewtheorem"
)

# Suffixes of valid LaTeX commands starting with \t (matched AFTER `\t`).
_VALID_T_COMMAND_SUFFIXES = (
    r"ext|extbf|extit|exttt|extrm|extsf|extnormal|imes|heta|heta|"
    r"o|au|an|anh|ilde|op|riangle|riangleq|ag|frac|herefore|"
    r"iny|oday|binom|hicksim|hickapprox|riangledown|riangleleft|riangleright"
)

# Single-word geometric/Greek commands commonly glued to point labels by LLMs.
_COLLIDING_PREFIX_CMDS = (
    r"Delta|Gamma|Theta|Lambda|Xi|Pi|Sigma|Upsilon|Phi|Psi|Omega|"
    r"angle|triangle|perp|parallel|vec|hat|bar"
)

_MATH_ENV_NAMES = (
    r"pmatrix|bmatrix|vmatrix|Vmatrix|matrix|Bmatrix|smallmatrix|"
    r"cases|aligned|align\*?|array|split|gather\*?|eqnarray\*?"
)

_MATH_ENV_RE = re.compile(
    rf"(\\begin\{{(?:{_MATH_ENV_NAMES})\}}[\s\S]*?\\end\{{(?:{_MATH_ENV_NAMES})\}})"
)

_TOKEN_SPLIT_RE = re.compile(
    r"(\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\$[^\$]+?\$|\\\([\s\S]*?\\\))"
)

_LITERAL_N_RE = re.compile(rf"(?<!\\)\\n(?!(?:{_VALID_N_COMMAND_SUFFIXES})(?![a-zA-Z]))")
_LITERAL_T_RE = re.compile(rf"(?<!\\)\\t(?!(?:{_VALID_T_COMMAND_SUFFIXES})(?![a-zA-Z]))")

# Matches things like \DeltaOMP, \angleAOP -> \Delta OMP, \angle AOP
_CMD_GLUED_LABEL_RE = re.compile(
    rf"\\({_COLLIDING_PREFIX_CMDS})([A-Z]{{2,}})\b"
)

# Matches stray caret typos like -^\sin\theta or +^\cos\theta
_BROKEN_CARET_CMD_RE = re.compile(r"([+\-])\^(\\[a-zA-Z]+)")

# Matches a math env followed directly by regional text without closing $
_REGIONAL_SPLIT_RE = re.compile(rf"([{REGIONAL_CHAR_CLS}][{REGIONAL_CHAR_CLS}\s,.:;!?()\-]*)")

# Matches literal glued regional+latin math boundary: e.g. શ્રેણિકAની or ઘટકa_{32}
_REGIONAL_BEFORE_MATH_RE = re.compile(
    rf"([{REGIONAL_CHAR_CLS}])(\$|\b[a-zA-Z]_(?:\{{[^}}]+\}}|[0-9a-zA-Z]+)|\\[a-zA-Z]+)"
)
_MATH_BEFORE_REGIONAL_RE = re.compile(
    rf"(\$|}}|[a-zA-Z0-9])([{REGIONAL_CHAR_CLS}])"
)


def _fix_literal_escapes(text: str) -> str:
    """Convert accidental literal \\n and \\t sequences into real whitespace."""
    # First normalize double-escaped \\n\\n or \\n that are clearly prose breaks
    s = text.replace("\\r\\n", "\n")
    s = _LITERAL_N_RE.sub("\n", s)
    s = _LITERAL_T_RE.sub(" ", s)
    return s


def _fix_common_llm_typos(text: str) -> str:
    """Repair common Gemini LaTeX typos discovered across production PDFs."""
    # -^\sin\theta -> -\sin\theta
    s = _BROKEN_CARET_CMD_RE.sub(r"\1\2", text)
    # \DeltaOMP -> \Delta OMP, \angleAOP -> \angle AOP
    s = _CMD_GLUED_LABEL_RE.sub(r"\\\1 \2", s)
    return s


def _split_regional_inside_math(math_content: str, delim_open: str, delim_close: str) -> str:
    """
    If a $...$ span illegally swallows regional-language prose (Gujarati, Hindi,
    Urdu, etc.) outside \\text{...}, split it so math stays isolated and prose
    is rendered cleanly in the document's regional font.
    """
    if not REGIONAL_SCRIPT_RE.search(math_content):
        return f"{delim_open}{math_content}{delim_close}"

    # Temporarily mask \text{...} / \mathrm{...} so intentional labels survive
    masked: List[str] = []

    def _mask(m: re.Match[str]) -> str:
        idx = len(masked)
        masked.append(m.group(0))
        return f"\x00MASK{idx}\x00"

    temp = re.sub(r"\\(?:text|mathrm|mathbf|operatorname)\{[^}]*\}", _mask, math_content)
    if not REGIONAL_SCRIPT_RE.search(temp):
        return f"{delim_open}{math_content}{delim_close}"

    # Split on runs of regional script characters (+ surrounding punctuation/spaces)
    parts = _REGIONAL_SPLIT_RE.split(temp)
    rebuilt: List[str] = []
    for idx, part in enumerate(parts):
        if not part:
            continue
        if idx % 2 == 1:
            # Regional prose — keep outside math delimiters with clean padding
            prose = part.strip()
            if prose:
                rebuilt.append(f" {prose} ")
        else:
            chunk = part.strip()
            if chunk:
                # Restore any masked \text{...}
                for m_i, orig in enumerate(masked):
                    chunk = chunk.replace(f"\x00MASK{m_i}\x00", orig)
                rebuilt.append(f"{delim_open}{chunk}{delim_close}")

    result = "".join(rebuilt)
    # Collapse excessive spaces created around punctuation
    result = re.sub(r"\s+([,.:;!?])", r"\1", result)
    result = re.sub(r" {2,}", " ", result).strip()
    return result


def _wrap_naked_math_envs(text: str) -> str:
    """Wrap un-delimited \\begin{bmatrix}...\\end{bmatrix} (etc.) in $...$."""
    parts = _TOKEN_SPLIT_RE.split(text)
    out: List[str] = []
    for i, part in enumerate(parts):
        if not part:
            continue
        if i % 2 == 1:
            out.append(part)
        else:
            wrapped = _MATH_ENV_RE.sub(lambda m: f"${m.group(1)}$", part)
            out.append(wrapped)
    return "".join(out)


def _fix_spacing_around_regional_and_math(text: str) -> str:
    """
    Prevent regional words from gluing to math tokens without inserting spaces
    inside words or splitting legitimate Indic matras/ligatures.
    """
    s = _REGIONAL_BEFORE_MATH_RE.sub(r"\1 \2", text)
    # Only add space after } or $ before regional script
    s = re.sub(rf"(\$|\\end\{{[^}}]+\}})([{REGIONAL_CHAR_CLS}])", r"\1 \2", s)
    return s


def sanitize_latex_text(text: str) -> str:
    """
    Deterministically repair common Gemini / JSON LaTeX formatting issues.
    Safe to call idempotently on already-clean text.
    """
    if not text or not isinstance(text, str):
        return text or ""

    # Skip code fences / smiles / cladogram / mapwork blocks completely
    if "```" in text:
        segments = re.split(r"(```[\s\S]*?```)", text)
        return "".join(
            seg if idx % 2 == 1 else sanitize_latex_text(seg)
            for idx, seg in enumerate(segments)
        )

    s = _fix_literal_escapes(text)
    s = _fix_common_llm_typos(s)

    # First handle delimited math spans that swallow regional scripts
    if "$" in s or "\\(" in s or "\\[" in s:
        tokens = _TOKEN_SPLIT_RE.split(s)
        rebuilt: List[str] = []
        for idx, tok in enumerate(tokens):
            if not tok:
                continue
            if idx % 2 == 1:
                if tok.startswith("$$") and tok.endswith("$$") and len(tok) >= 4:
                    rebuilt.append(_split_regional_inside_math(tok[2:-2], "$$", "$$"))
                elif tok.startswith("\\[") and tok.endswith("\\]") and len(tok) >= 4:
                    rebuilt.append(_split_regional_inside_math(tok[2:-2], "\\[", "\\]"))
                elif tok.startswith("\\(") and tok.endswith("\\)") and len(tok) >= 4:
                    rebuilt.append(_split_regional_inside_math(tok[2:-2], "\\(", "\\)"))
                elif tok.startswith("$") and tok.endswith("$") and len(tok) >= 2:
                    rebuilt.append(_split_regional_inside_math(tok[1:-1], "$", "$"))
                else:
                    rebuilt.append(tok)
            else:
                rebuilt.append(tok)
        s = "".join(rebuilt)

    # Wrap naked \begin{...}...\end{...} outside existing delimiters
    if "\\begin{" in s:
        s = _wrap_naked_math_envs(s)

    s = _fix_spacing_around_regional_and_math(s)
    return s


def validate_latex_syntax(text: str) -> List[str]:
    """
    Lightweight syntax validator for academic LaTeX text.
    Returns a list of issue codes (empty list means clean).
    """
    issues: List[str] = []
    if not text or not isinstance(text, str):
        return issues

    # Count unescaped single $ signs (ignoring $$ pairs)
    no_escaped = text.replace(r"\$", "")
    no_display = no_escaped.replace("$$", "")
    if no_display.count("$") % 2 == 1:
        issues.append("unbalanced_dollar_delimiters")

    # Check \begin{env} vs \end{env}
    begins = re.findall(r"\\begin\{([^}]+)\}", text)
    ends = re.findall(r"\\end\{([^}]+)\}", text)
    if sorted(begins) != sorted(ends):
        issues.append(f"unmatched_begin_end:{begins}!={ends}")

    # Check curly brace balance
    depth = 0
    for i, ch in enumerate(text):
        if i > 0 and text[i - 1] == "\\":
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                issues.append("unbalanced_braces")
                break
    if depth > 0 and "unbalanced_braces" not in issues:
        issues.append("unbalanced_braces")

    # Broken caret-backslash typo
    if _BROKEN_CARET_CMD_RE.search(text):
        issues.append("broken_caret_backslash")

    # Literal \n outside valid commands
    if _LITERAL_N_RE.search(text):
        issues.append("literal_newline_escape")

    # Regional script still inside a $...$ span (outside \text{...})
    for m in _TOKEN_SPLIT_RE.finditer(text):
        inner = m.group(1)
        if inner.startswith("$$"):
            inner = inner[2:-2]
        elif inner.startswith(("\\[", "\\(")):
            inner = inner[2:-2]
        else:
            inner = inner[1:-1]
        stripped = re.sub(r"\\(?:text|mathrm|mathbf|operatorname)\{[^}]*\}", "", inner)
        if REGIONAL_SCRIPT_RE.search(stripped):
            issues.append("regional_text_inside_math")
            break

    return issues


def safe_truncate_latex(text: str, max_len: int = 120) -> str:
    """
    Truncate `text` near `max_len` WITHOUT ever slicing inside `$...$`, `$$...$$`,
    `\\(...\\)`, `\\[...\\]`, or `\\begin{env}...\\end{env}`.
    Prevents broken formulas like `\\begin{bmatrix} 2 & 6 \\end{b` in fallback questions.
    """
    s = (text or "").strip()
    if len(s) <= max_len:
        return s

    # Protect every math span and \begin...\end environment as an atomic unit
    protected_re = re.compile(
        rf"(\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\$[^\$]+?\$|\\\([\s\S]*?\\\)|\\begin\{{(?:{_MATH_ENV_NAMES})\}}[\s\S]*?\\end\{{(?:{_MATH_ENV_NAMES})\}})"
    )
    parts: List[str] = []
    pos = 0
    for m in protected_re.finditer(s):
        if m.start() > pos:
            parts.append(s[pos : m.start()])
        parts.append(m.group(0))
        pos = m.end()
    if pos < len(s):
        parts.append(s[pos:])

    out: List[str] = []
    total = 0
    for part in parts:
        is_math = bool(protected_re.fullmatch(part))
        if total + len(part) <= max_len:
            out.append(part)
            total += len(part)
        elif is_math:
            # Keep whole atomic math block if we have room for at least a short question,
            # otherwise stop cleanly BEFORE opening it.
            if total == 0:
                out.append(part)
            break
        else:
            remaining = max(0, max_len - total)
            if remaining > 10:
                clipped = part[:remaining].rsplit(" ", 1)[0].rstrip(" ,;:")
                if clipped:
                    out.append(clipped)
            break

    result = "".join(out).strip()
    # Safety net: if somehow an unbalanced $ remains, drop from the last dangling $
    if result.replace("$$", "").count("$") % 2 == 1:
        last_d = result.rfind("$")
        if last_d > 0:
            result = result[:last_d].rstrip(" ,;:")
    return result or s


def validate_question_latex(text: str, *, use_mathjax: bool = True) -> List[str]:
    """
    Full validation combining deterministic Phase 1 checks with the real MathJax
    TeX parser (when available). Returns a list of human-readable issues.
    """
    issues = validate_latex_syntax(text)
    if not use_mathjax or not text:
        return issues
    try:
        from papers.services.math_renderer import validate_text_math_blocks

        for err in validate_text_math_blocks(text):
            issues.append(f"mathjax_parse_error:{err['latex'][:60]} -> {err['error']}")
    except Exception:
        pass
    return issues

