"""
Ultra-Low-RAM Examination Paper & Answer Key PDF Generator (PyMuPDF Story).

Generates publication-grade A4 examination question papers and teacher answer keys
visually matching the board-exam PrintablePaperSheet layout in classic black-and-white
formatting with full Unicode shaping (English, Hindi/Sanskrit Devanagari, Urdu/Arabic RTL,
Math symbols, tables, code blocks, SMILES/cladograms, and diagrams).

Designed specifically for constrained containers (~100 MB free RAM on Render):
- Uses temporary disk files for MuPDF `DocumentWriter` + `subset_fonts()` (~25-60 KB/PDF).
- Shares a single downscaled diagram image cache folder across multi-set ZIP exports so
  diagrams are downloaded and decoded at most once per unique asset.
"""

from __future__ import annotations

import gc
import html
import io
import logging
import os
import re
import tempfile
from typing import Any, Dict, List, Optional, Tuple, Union

import pymupdf

from papers.docx_export import GREEK_SYMBOLS, MATH_OPERATORS, ExamPaperDocxService
from papers.models import PaperVersion
from papers.publishing import ExamSection, FormattedExamQuestion, PaperPublishingService

logger = logging.getLogger(__name__)


def format_friendly_version_name(
    version_label: Any,
    *,
    proficiency_tier: Optional[int] = None,
    proficiency_label: Optional[str] = None,
    variant_index: Optional[int] = None,
) -> Tuple[str, str]:
    """
    Convert internal tier/set codes (like 'T1-S1') into clear human-readable labels.

    Returns ``(display_name, filename_slug)``, e.g.:
      - Tiered:    ('Starter • Set 1', 'Starter_Set_1')
      - Non-tier:  ('Version A', 'Version_A')
    """
    raw_label = str(version_label or "A").strip() or "A"
    parsed_tier: Optional[int] = proficiency_tier
    parsed_set: Optional[int] = variant_index

    tier_match = re.match(r"^T(\d+)-S(\d+)$", raw_label, flags=re.IGNORECASE)
    if tier_match:
        if parsed_tier is None:
            parsed_tier = int(tier_match.group(1))
        if parsed_set is None:
            parsed_set = int(tier_match.group(2))

    if parsed_tier is not None and int(parsed_tier) >= 1:
        from users.tiers import get_proficiency_label

        t_name = str(proficiency_label or get_proficiency_label(int(parsed_tier))).strip() or f"Level {parsed_tier}"
        set_num = max(1, int(parsed_set or 1))
        display_name = f"{t_name} • Set {set_num}"
        safe_tier_slug = re.sub(r'[\\/:*?"<>|\s]+', "_", t_name).strip("_") or f"Tier_{parsed_tier}"
        file_slug = f"{safe_tier_slug}_Set_{set_num}"
        return display_name, file_slug

    clean_v = re.sub(r'[\\/:*?"<>|\s]+', "_", raw_label).strip("_") or "A"
    return f"Version {raw_label}", f"Version_{clean_v}"


def build_paper_export_filename(
    raw_title: Optional[str],
    version_label: Any,
    *,
    subjects: Optional[List[str]] = None,
    target: str = "paper",
    ext: str = "pdf",
    proficiency_tier: Optional[int] = None,
    proficiency_label: Optional[str] = None,
    variant_index: Optional[int] = None,
) -> Tuple[str, str]:
    """
    Build clean human-readable filenames matching Browser Save-as-PDF naming:
      - Tiered Paper:      `<Clean Title>_Starter_Set_1.pdf`
      - Tiered Answer Key: `<Clean Title>_Starter_Set_1_Answer_Key.pdf`
      - Standard Paper:    `<Clean Title>_Version_A.pdf`
    Returns `(clean_title, full_filename)`.
    """
    clean_title = ExamPaperDocxService.clean_paper_title(raw_title, subjects=subjects)
    safe_title = re.sub(r'[\\/:*?"<>|]+', " ", clean_title)
    safe_title = re.sub(r"\s+", " ", safe_title).strip() or "Exam Paper"
    _, v_slug = format_friendly_version_name(
        version_label,
        proficiency_tier=proficiency_tier,
        proficiency_label=proficiency_label,
        variant_index=variant_index,
    )

    suffix = "_Answer_Key" if target == "answer-key" else ""
    clean_ext = ext.lstrip(".").lower() or "pdf"
    filename = f"{safe_title}_{v_slug}{suffix}.{clean_ext}"
    return clean_title, filename


PDF_BASE_CSS = """
* {
    box-sizing: border-box;
}
body {
    font-size: 9.8pt;
    line-height: 1.46;
    color: #0f172a;
    margin: 0;
    padding: 0;
}
.inst-header {
    text-align: center;
    border-bottom: 1.5pt solid #000000;
    padding-bottom: 8pt;
    margin-bottom: 9pt;
}
.school-name {
    font-size: 10pt;
    font-weight: bold;
    color: #000000;
    letter-spacing: 0.9pt;
    text-transform: uppercase;
    margin: 0 0 3pt 0;
}
.paper-title {
    font-size: 18pt;
    font-weight: bold;
    color: #000000;
    text-transform: uppercase;
    letter-spacing: 0.2pt;
    margin: 0 0 6pt 0;
}
.key-banner {
    display: inline-block;
    border: 1pt solid #000000;
    background-color: #f3f4f6;
    color: #000000;
    font-size: 8pt;
    font-weight: bold;
    letter-spacing: 0.5pt;
    text-transform: uppercase;
    padding: 2pt 8pt;
    margin: 0 0 5pt 0;
}
.meta-bar {
    width: 100%;
    border-collapse: collapse;
    border-top: 0.6pt solid #cbd5e1;
    margin-top: 3pt;
    font-size: 8pt;
    font-weight: bold;
    color: #000000;
}
.meta-bar td {
    padding: 4pt 2pt 2pt 2pt;
    border: none;
}
.subject-line {
    font-size: 8.2pt;
    font-weight: bold;
    color: #000000;
    margin-top: 2pt;
}
.instructions-row {
    text-align: left;
    font-size: 8.3pt;
    font-style: italic;
    color: #1e293b;
    border-top: 0.6pt dashed #cbd5e1;
    margin-top: 5pt;
    padding-top: 4pt;
}
.cand-box {
    width: 100%;
    border-collapse: collapse;
    border: 1pt solid #000000;
    margin-top: 6pt;
    margin-bottom: 10pt;
    font-size: 8pt;
    color: #000000;
}
.cand-box td {
    padding: 4.5pt 8pt;
    border: none;
}
.section-hdr {
    border-top: 1.4pt solid #000000;
    border-bottom: 1.4pt solid #000000;
    background-color: #f5f6f7;
    padding: 5pt 7pt;
    margin: 12pt 0 7pt 0;
}
.section-hdr-table {
    width: 100%;
    border-collapse: collapse;
}
.section-hdr-table td {
    border: none;
    padding: 0;
    vertical-align: top;
}
.section-title {
    font-size: 9.8pt;
    font-weight: bold;
    text-transform: uppercase;
    color: #000000;
    letter-spacing: 0.3pt;
}
.section-meta {
    font-size: 8.2pt;
    font-weight: bold;
    color: #000000;
    text-align: right;
    white-space: nowrap;
}
.section-sub {
    font-size: 8.3pt;
    font-style: italic;
    color: #1e293b;
    margin-top: 2pt;
}
.case-box {
    border-left: 2.5pt solid #0284c7;
    background-color: #f0f9ff;
    padding: 5pt 8pt;
    margin: 5pt 0 5pt 0;
    font-size: 8.8pt;
    font-style: italic;
    color: #0f172a;
}
.question-block {
    margin: 6pt 0 9pt 0;
}
.q-header-table {
    width: 100%;
    border-collapse: collapse;
}
.q-header-table td {
    border: none;
    padding: 0;
    vertical-align: top;
}
.q-stem-cell {
    font-size: 9.8pt;
    color: #000000;
    padding-right: 10pt;
}
.q-num {
    font-weight: bold;
    color: #000000;
}
.q-marks-cell {
    width: 68pt;
    text-align: right;
    white-space: nowrap;
    font-size: 8.3pt;
    font-weight: bold;
    color: #000000;
}
.diagram-wrap {
    text-align: center;
    margin: 6pt 0 5pt 0;
}
.diagram-frame-tbl {
    margin: 0 auto;
    border-collapse: collapse;
}
.diagram-frame-tbl td {
    border: 0.6pt solid #cbd5e1;
    padding: 3pt;
    text-align: center;
}
.diagram-caption {
    font-size: 8pt;
    font-style: italic;
    color: #475569;
    margin-top: 2pt;
}
.diagram-fallback {
    font-size: 8.5pt;
    font-style: italic;
    color: #334155;
    text-align: center;
    margin: 4pt 0;
}
.opts-table {
    width: 96%;
    border-collapse: collapse;
    margin: 4pt 0 2pt 16pt;
}
.opts-table td {
    padding: 1.5pt 8pt 1.5pt 0;
    vertical-align: top;
    font-size: 9.2pt;
    color: #000000;
    border: none;
}
.data-table {
    width: 95%;
    border-collapse: collapse;
    margin: 4pt 0 5pt 16pt;
    font-size: 8.3pt;
}
.data-table th {
    background-color: #f1f5f9;
    border: 0.6pt solid #94a3b8;
    padding: 3pt 5pt;
    font-weight: bold;
    color: #000000;
}
.data-table td {
    border: 0.5pt solid #cbd5e1;
    padding: 2.5pt 5pt;
    color: #000000;
}
.special-box {
    border: 0.6pt solid #cbd5e1;
    background-color: #f8fafc;
    padding: 5pt 8pt;
    margin: 4pt 0 4pt 16pt;
    font-size: 8.5pt;
}
.code-box {
    border: 0.6pt solid #cbd5e1;
    background-color: #f1f5f9;
    padding: 5pt 7pt;
    margin: 4pt 0 4pt 16pt;
    font-family: monospace;
    font-size: 8pt;
    white-space: pre-wrap;
    color: #0f172a;
}
.answer-line-solid {
    border-bottom: 0.7pt solid #cbd5e1;
    height: 15pt;
    margin-left: 16pt;
    margin-bottom: 2pt;
}
.answer-line-dashed {
    border-bottom: 0.7pt dashed #cbd5e1;
    height: 15pt;
    margin-left: 16pt;
    margin-bottom: 2pt;
}
.answer-line-dotted {
    border-bottom: 0.7pt dashed #cbd5e1;
    height: 15pt;
    margin-left: 16pt;
    margin-bottom: 2pt;
}
.solution-box {
    border-left: 2pt solid #000000;
    background-color: #f8fafc;
    padding: 4pt 8pt;
    margin: 4pt 0 4pt 16pt;
    font-size: 9pt;
    color: #0f172a;
}
.solution-meta {
    font-size: 7.8pt;
    color: #475569;
    margin-top: 2pt;
}
.end-marker {
    text-align: center;
    font-size: 8pt;
    font-weight: bold;
    letter-spacing: 0.6pt;
    color: #475569;
    border-top: 1.4pt solid #000000;
    padding-top: 8pt;
    margin-top: 16pt;
}
.rtl {
    direction: rtl;
    text-align: right;
    unicode-bidi: embed;
}
.ltr {
    direction: ltr;
    text-align: left;
    unicode-bidi: isolate;
}
.mat-tbl {
    display: inline-table;
    border-collapse: collapse;
    vertical-align: middle;
    margin: 1pt 3pt;
}
.mat-tbl td {
    border: none;
    padding: 1pt 4pt;
    text-align: center;
    font-size: 9pt;
    line-height: 1.15;
    color: #000000;
}
.mat-tbl td.mat-br-l {
    border-left: 1.2pt solid #000000;
    border-top: 1.2pt solid #000000;
    border-bottom: 1.2pt solid #000000;
    width: 3pt;
    padding: 0;
}
.mat-tbl td.mat-br-r {
    border-right: 1.2pt solid #000000;
    border-top: 1.2pt solid #000000;
    border-bottom: 1.2pt solid #000000;
    width: 3pt;
    padding: 0;
}
.mat-tbl td.mat-det-l {
    border-left: 1.1pt solid #000000;
    width: 2pt;
    padding: 0;
}
.mat-tbl td.mat-det-r {
    border-right: 1.1pt solid #000000;
    width: 2pt;
    padding: 0;
}
.mat-tbl td.mat-dbl-l {
    border-left: 2.2pt double #000000;
    width: 3pt;
    padding: 0;
}
.mat-tbl td.mat-dbl-r {
    border-right: 2.2pt double #000000;
    width: 3pt;
    padding: 0;
}
.mat-tbl td.mat-case-l {
    border-left: 1.5pt solid #000000;
    width: 4pt;
    padding: 0;
}
.mat-tbl td.mat-case-cell {
    text-align: left;
    padding: 1pt 5pt;
}
.math-svg-inline {
    display: inline-block;
    vertical-align: middle;
    margin: 0 1pt;
}
.math-svg-display {
    display: block;
    text-align: center;
    margin: 4pt auto;
}
.math-block-tbl {
    border-collapse: collapse;
    margin: 4pt 0 5pt 0;
}
.math-block-tbl td {
    border: none;
    padding: 2pt 0;
    vertical-align: middle;
}
"""


class ExamPaperPdfService:
    """
    Memory-safe HTML->PDF generator built on PyMuPDF Story + DocumentWriter.
    Visually mirrors PrintablePaperSheet.tsx (classic black-and-white board exam format)
    and can share an asset directory cache across bulk ZIP exports to keep RAM flat.
    """

    def __init__(
        self,
        *,
        asset_dir: Optional[str] = None,
        diagram_cache: Optional[Dict[str, Optional[Tuple[str, int, int]]]] = None,
    ):
        self.publishing_service = PaperPublishingService()
        self.docx_helper = ExamPaperDocxService()
        self._owns_asset_dir = asset_dir is None
        self.asset_dir = asset_dir
        self._diagram_cache: Dict[str, Optional[Tuple[str, int, int]]] = (
            diagram_cache if diagram_cache is not None else {}
        )

    def _ensure_asset_dir(self) -> str:
        if not self.asset_dir:
            self.asset_dir = tempfile.mkdtemp(prefix="qgs_pdf_assets_")
        return self.asset_dir

    def cleanup_assets(self) -> None:
        if self._owns_asset_dir and self.asset_dir and os.path.isdir(self.asset_dir):
            import shutil

            shutil.rmtree(self.asset_dir, ignore_errors=True)
            self.asset_dir = None

    # ------------------------------------------------------------------
    # Math / Text / Content Conversion Helpers
    # ------------------------------------------------------------------

    _BLACKBOARD_MAP = {
        "R": "ℝ",
        "N": "ℕ",
        "Z": "ℤ",
        "Q": "ℚ",
        "C": "ℂ",
        "W": "𝕎",
    }

    _MATRIX_ENV_RE = re.compile(
        r"\\begin\{(bmatrix|pmatrix|vmatrix|Vmatrix|matrix|Bmatrix|smallmatrix|cases)\}([\s\S]*?)\\end\{\1\}"
    )

    @classmethod
    def _render_matrix_html(cls, env: str, body: str) -> str:
        """Render LaTeX matrix/determinant/cases environments as clean inline HTML tables."""
        cleaned_body = body.strip()
        # Split rows on \\ (with optional spacing like \\[2pt])
        raw_rows = re.split(r"\\\\(?:\[[^\]]*\])?", cleaned_body)
        rows = [r.strip() for r in raw_rows if r.strip()]
        if not rows:
            return ""

        num_rows = len(rows)
        left_cls, right_cls = "", ""
        if env in ("bmatrix", "smallmatrix"):
            left_cls, right_cls = "mat-br-l", "mat-br-r"
        elif env == "vmatrix":
            left_cls, right_cls = "mat-det-l", "mat-det-r"
        elif env == "Vmatrix":
            left_cls, right_cls = "mat-dbl-l", "mat-dbl-r"
        elif env == "pmatrix":
            left_cls, right_cls = "", ""
        elif env == "cases":
            left_cls, right_cls = "mat-case-l", ""

        trs: List[str] = []
        for r_idx, row_str in enumerate(rows):
            cells = [cls._math_token_to_html(c.strip()) for c in row_str.split("&")]
            row_html = ""
            if r_idx == 0 and left_cls:
                row_html += f'<td class="{left_cls}" rowspan="{num_rows}"></td>'
            elif r_idx == 0 and env == "pmatrix":
                row_html += f'<td rowspan="{num_rows}" style="font-size:{max(12, num_rows * 10)}pt;padding:0 1pt;">(</td>'
            elif r_idx == 0 and env == "Bmatrix":
                row_html += f'<td rowspan="{num_rows}" style="font-size:{max(12, num_rows * 10)}pt;padding:0 1pt;">{{</td>'

            cell_cls = ' class="mat-case-cell"' if env == "cases" else ""
            row_html += "".join(f"<td{cell_cls}>{c}</td>" for c in cells)

            if r_idx == 0 and right_cls:
                row_html += f'<td class="{right_cls}" rowspan="{num_rows}"></td>'
            elif r_idx == 0 and env == "pmatrix":
                row_html += f'<td rowspan="{num_rows}" style="font-size:{max(12, num_rows * 10)}pt;padding:0 1pt;">)</td>'
            elif r_idx == 0 and env == "Bmatrix":
                row_html += f'<td rowspan="{num_rows}" style="font-size:{max(12, num_rows * 10)}pt;padding:0 1pt;">}}</td>'

            trs.append(f"<tr>{row_html}</tr>")

        return f'<table class="mat-tbl"><tbody>{"".join(trs)}</tbody></table>'

    @classmethod
    def _math_token_to_html(cls, math_str: str) -> str:
        s = ExamPaperDocxService.clean_latex(math_str)
        if s.startswith("$$") and s.endswith("$$") and len(s) >= 4:
            s = s[2:-2].strip()
        elif s.startswith("\\[") and s.endswith("\\]") and len(s) >= 4:
            s = s[2:-2].strip()
        elif s.startswith("$") and s.endswith("$") and len(s) >= 2:
            s = s[1:-1].strip()
        elif s.startswith("\\(") and s.endswith("\\)") and len(s) >= 4:
            s = s[2:-2].strip()

        # Extract matrix/determinant/cases environments first as placeholders so
        # inner math is converted independently and never escaped as raw HTML.
        matrix_blocks: List[str] = []

        def _stash_matrix(m: re.Match[str]) -> str:
            idx = len(matrix_blocks)
            matrix_blocks.append(cls._render_matrix_html(m.group(1), m.group(2)))
            return f"\x00MAT{idx}\x00"

        s = cls._MATRIX_ENV_RE.sub(_stash_matrix, s)

        # Strip sizing/display directives that have no HTML equivalent
        s = re.sub(r"\\(?:displaystyle|textstyle|scriptstyle|scriptscriptstyle)\b", "", s)
        s = re.sub(r"\\(?:left|right|bigl|bigr|Bigl|Bigr|biggl|biggr|Biggl|Biggr|big|Big|bigg|Bigg)(?=[\(\[\{\|\.\)\]\}])", "", s)
        s = re.sub(r"\\(?:left|right)\b\s*", "", s)

        # Unwrap text/font containers (iteratively for simple nesting)
        for _ in range(3):
            s = re.sub(r"\\mathbb\{([A-Z])\}", lambda m: cls._BLACKBOARD_MAP.get(m.group(1), m.group(1)), s)
            s = re.sub(r"\\(?:text|mathrm|mathbf|operatorname|ce|textbf|textit|mathit)\{([^{}]*)\}", r"\1", s)
            s = re.sub(r"\\(?:vec|hat|bar|overline)\{([^{}]*)\}", r"\1", s)

        # Handle \sqrt FIRST (inner-to-outer), then \frac/\dfrac/\tfrac (inner-to-outer)
        # so nested \frac{\sqrt{3}}{2} renders cleanly as (√3 / 2).
        for _ in range(4):
            prev = s
            s = re.sub(r"\\sqrt\[([^{}]+)\]\{([^{}]+)\}", r"<sup>\1</sup>√(\2)", s)
            s = re.sub(r"\\sqrt\{([^{}]+)\}", r"√(\1)", s)
            s = re.sub(r"\\sqrt\s*([a-zA-Z0-9])", r"√\1", s)
            s = re.sub(r"\\(?:frac|dfrac|tfrac)\{([^{}]+)\}\{([^{}]+)\}", r"(\1 / \2)", s)
            if s == prev:
                break

        # Replace Greek symbols & math operators (including trig/log/set/logic/geometry)
        for sym, repl in GREEK_SYMBOLS.items():
            s = re.sub(re.escape(sym) + r"(?![a-zA-Z])", repl, s)
        for op, repl in MATH_OPERATORS:
            s = re.sub(re.escape(op) + r"(?![a-zA-Z])", repl, s)

        s = re.sub(r"\\[,;!:]|\\quad|\\qquad", " ", s)
        s = s.replace(r"\{", "{").replace(r"\}", "}")
        # Clean redundant double parentheses created by (\frac inside (...)): ((31π / 3)) -> (31π / 3)
        for _ in range(2):
            s = re.sub(r"\(\(([^()]+)\)\)", r"(\1)", s)

        # Convert subscripts and superscripts while preserving HTML entities & matrix placeholders
        sub_super_pattern = re.compile(r"([\^_])(?:\{([^}]+)\}|([a-zA-Z0-9+\-]))")
        parts: List[str] = []
        pos = 0
        for m in sub_super_pattern.finditer(s):
            if m.start() > pos:
                parts.append(html.escape(s[pos : m.start()]))
            tag = "sup" if m.group(1) == "^" else "sub"
            val = m.group(2) if m.group(2) is not None else m.group(3)
            parts.append(f"<{tag}>{html.escape(val)}</{tag}>")
            pos = m.end()
        if pos < len(s):
            parts.append(html.escape(s[pos:]))

        rendered = "".join(parts)
        # Render Markdown **bold** if an un-delimited prose+math chunk passed through
        rendered = re.sub(r"\*\*([^*]+?)\*\*", r"<b>\1</b>", rendered)
        for idx, mat_html in enumerate(matrix_blocks):
            rendered = rendered.replace(f"\x00MAT{idx}\x00", mat_html)
        return rendered

    @classmethod
    def _escape_and_format_plain(cls, chunk: str) -> str:
        """Escape plain prose, clean raw figure IDs & plain-text trig^-1, and render **bold**."""
        # Strip raw internal diagram IDs like `fig_p30_vdiag_2`
        cleaned = re.sub(r"\s*\bfig_p\d+_[a-zA-Z0-9_]+\b\s*", " ", chunk)
        cleaned = re.sub(r" {2,}", " ", cleaned)
        escaped = html.escape(cleaned)
        # Render plain-text inverse trig like `Cos^-1` / `Cosec^-1` cleanly
        escaped = re.sub(
            r"\b(sin|cos|tan|cot|sec|cosec|csc)\^-1\b",
            lambda m: f"{m.group(1)}<sup>-1</sup>",
            escaped,
            flags=re.IGNORECASE,
        )
        # Render **bold** as <b>bold</b>
        escaped = re.sub(r"\*\*([^*]+?)\*\*", r"<b>\1</b>", escaped)
        return escaped.replace("\n", "<br/>")

    @classmethod
    def _strip_math_delimiters(cls, math_str: str) -> Tuple[str, bool]:
        """Strip `$...$`, `$$...$$`, `\\(...\\)`, `\\[...\\]` and return `(inner, is_display)`."""
        s = ExamPaperDocxService.clean_latex(math_str)
        if s.startswith("$$") and s.endswith("$$") and len(s) >= 4:
            return s[2:-2].strip(), True
        if s.startswith("\\[") and s.endswith("\\]") and len(s) >= 4:
            return s[2:-2].strip(), True
        if s.startswith("$") and s.endswith("$") and len(s) >= 2:
            return s[1:-1].strip(), False
        if s.startswith("\\(") and s.endswith("\\)") and len(s) >= 4:
            return s[2:-2].strip(), False
        return s.strip(), False

    @classmethod
    def _render_math_svg_html(
        cls,
        math_str: str,
        asset_dir: Optional[str],
        *,
        is_display: bool = False,
        font_size_pt: float = 9.8,
    ) -> Optional[str]:
        """Render a math expression as standalone vector SVG via MathJax, returning HTML or None."""
        if not asset_dir:
            return None
        from papers.services.math_renderer import render_latex_to_svg_file

        inner, detected_disp = cls._strip_math_delimiters(math_str)
        if not inner:
            return ""
        disp = is_display or detected_disp
        result = render_latex_to_svg_file(
            inner,
            asset_dir,
            display=disp,
            font_size_pt=font_size_pt,
        )
        if result is None:
            return None
        rel_name, w_pt, h_pt, va_pt = result
        # Tall SVGs (2-3 row matrices, determinants, cases, big integrals) clip/overlap
        # adjacent lines when kept inline in PyMuPDF Story, so place them in a dedicated
        # borderless table row that reserves the FULL vertical height.
        if disp or h_pt > 15.5:
            img_tag = f'<img src="{html.escape(rel_name)}" width="{w_pt:.2f}" height="{h_pt:.2f}"/>'
            align = ' align="center"' if disp else ""
            return f'<table class="math-block-tbl"{align}><tr><td>{img_tag}</td></tr></table>'

        # PyMuPDF Story anchors vertical-align:0pt slightly below the serif alphabetic
        # baseline (~0.14 * font_size_pt); lift inline MathJax SVGs so baselines match.
        aligned_va_pt = va_pt + font_size_pt * 0.14
        return (
            f'<img src="{html.escape(rel_name)}" width="{w_pt:.2f}" height="{h_pt:.2f}" '
            f'style="vertical-align:{aligned_va_pt:.2f}pt;margin:0 0.5pt;"/>'
        )

    @classmethod
    def _render_text_to_html(
        cls,
        text: Any,
        *,
        asset_dir: Optional[str] = None,
        font_size_pt: float = 9.8,
    ) -> str:
        if text is None:
            return ""
        from generation.services.latex_validator import sanitize_latex_text

        text_str = sanitize_latex_text(str(text))
        tokens = re.split(
            r"(\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\$[^\$]+?\$|\\\([\s\S]*?\\\))",
            text_str,
        )
        out: List[str] = []
        for token in tokens:
            if not token:
                continue
            is_disp = (
                (token.startswith("$$") and token.endswith("$$") and len(token) >= 4)
                or (token.startswith("\\[") and token.endswith("\\]") and len(token) >= 4)
            )
            is_inline = (
                (token.startswith("$") and token.endswith("$") and len(token) >= 2)
                or (token.startswith("\\(") and token.endswith("\\)") and len(token) >= 4)
            )
            if is_disp or is_inline:
                svg_html = cls._render_math_svg_html(
                    token,
                    asset_dir,
                    is_display=is_disp,
                    font_size_pt=font_size_pt,
                )
                if svg_html is not None:
                    out.append(svg_html)
                    continue
                inner = cls._math_token_to_html(token)
                # Keep matrices upright inside <span>; italicize regular inline expressions
                if 'class="mat-tbl"' in inner:
                    out.append(inner)
                else:
                    out.append(f"<i>{inner}</i>")
            elif ("\\" in token and re.search(r"\\[a-zA-Z]{2,}", token)) or re.search(
                r"[a-zA-Z0-9\)](\^\{[^}]+\}|_\{[^}]+\})", token
            ):
                # Convert math fragments even when LLM forgot $...$ wrappers
                out.append(cls._math_token_to_html(token))
            else:
                out.append(cls._escape_and_format_plain(token))
        return "".join(out)

    def _text_to_html(self, text: Any, *, font_size_pt: float = 9.8) -> str:
        """Render rich text + textbook-grade MathJax SVG math (with Phase 1 fallback)."""
        return self._render_text_to_html(
            text,
            asset_dir=self._ensure_asset_dir(),
            font_size_pt=font_size_pt,
        )

    def _resolve_and_cache_diagram(self, diagram: Dict[str, Any]) -> Optional[Tuple[str, int, int]]:
        """
        Resolve diagram image bytes, normalize/downscale to crisp print width (max 880px),
        save to temp asset directory once per unique diagram, and return `(filename, width_pt, height_pt)`.
        """
        if not diagram or not isinstance(diagram, dict):
            return None

        fig_id = str(diagram.get("figure_id") or diagram.get("id") or "").strip()
        img_url = str(diagram.get("image_url") or "").strip()
        cache_key = fig_id or img_url
        if not cache_key:
            return None

        if cache_key in self._diagram_cache:
            return self._diagram_cache[cache_key]

        raw_bytes = self.docx_helper._resolve_diagram_bytes(diagram)
        if not raw_bytes:
            self._diagram_cache[cache_key] = None
            return None

        asset_dir = self._ensure_asset_dir()
        safe_key = re.sub(r"[^a-zA-Z0-9_\-]", "_", cache_key)[:48] or f"fig_{len(self._diagram_cache)}"
        ext = "jpg"
        final_bytes = raw_bytes
        width_pt = 250
        height_pt = 155

        try:
            from PIL import Image

            with Image.open(io.BytesIO(raw_bytes)) as pil_img:
                w_px, h_px = pil_img.size
                if w_px > 880:
                    new_h = max(1, int(round(h_px * (880.0 / w_px))))
                    pil_img = pil_img.resize((880, new_h), Image.Resampling.LANCZOS)
                    w_px, h_px = pil_img.size

                has_alpha = "A" in pil_img.mode
                out_buf = io.BytesIO()
                if has_alpha:
                    ext = "png"
                    pil_img.convert("RGBA").save(out_buf, format="PNG", optimize=True)
                else:
                    ext = "jpg"
                    pil_img.convert("RGB").save(out_buf, format="JPEG", quality=85, optimize=True)
                final_bytes = out_buf.getvalue()

                if w_px > 0 and h_px > 0:
                    aspect = w_px / float(h_px)
                    if aspect < 0.75:
                        height_pt = 170
                        width_pt = max(60, int(round(height_pt * aspect)))
                    elif aspect > 2.4:
                        width_pt = 310
                        height_pt = max(45, int(round(width_pt / aspect)))
                    else:
                        width_pt = 240
                        height_pt = max(60, int(round(width_pt / aspect)))
        except Exception:
            ext = "png"

        rel_name = f"{safe_key}_{len(self._diagram_cache)}.{ext}"
        full_path = os.path.join(asset_dir, rel_name)
        try:
            with open(full_path, "wb") as img_f:
                img_f.write(final_bytes)
            info = (rel_name, width_pt, height_pt)
            self._diagram_cache[cache_key] = info
            return info
        except Exception:
            self._diagram_cache[cache_key] = None
            return None

    def _render_blocks_html(self, question_text: str, is_rtl: bool = False) -> Tuple[str, str]:
        """
        Parse structured markdown blocks inside question_text.
        Returns `(inline_lead_html, extra_blocks_html)`.
        """
        blocks = self.docx_helper._parse_content_blocks(question_text)
        if not blocks:
            return self._text_to_html(question_text), ""

        lead_html = ""
        rest = blocks
        if blocks[0]["type"] == "text":
            lead_html = self._text_to_html(blocks[0]["content"])
            rest = blocks[1:]

        extra_parts: List[str] = []
        rtl_cls = " rtl" if is_rtl else ""
        for blk in rest:
            btype = blk.get("type")
            if btype == "table":
                headers = blk.get("headers") or []
                rows = blk.get("rows") or []
                ths = "".join(f"<th>{self._text_to_html(h)}</th>" for h in headers)
                trs = []
                for row in rows:
                    tds = "".join(
                        f"<td>{self._text_to_html(row[i] if i < len(row) else '')}</td>"
                        for i in range(len(headers))
                    )
                    trs.append(f"<tr>{tds}</tr>")
                extra_parts.append(
                    f'<table class="data-table"><thead><tr>{ths}</tr></thead>'
                    f'<tbody>{"".join(trs)}</tbody></table>'
                )
            elif btype == "code":
                lang = str(blk.get("lang") or "").strip().upper()
                hdr = f"<div><b>[{html.escape(lang)} CODE]</b></div>" if lang else ""
                extra_parts.append(
                    f'<div class="code-box">{hdr}{html.escape(blk.get("content", ""))}</div>'
                )
            elif btype == "chemical":
                smiles = str(blk.get("content") or "").strip()
                extra_parts.append(
                    f'<div class="special-box"><b>Chemical Structure (SMILES):</b> '
                    f'<code>{html.escape(smiles)}</code></div>'
                )
            elif btype in ("cladogram", "map"):
                title = "Cladogram / Lineage" if btype == "cladogram" else "Map Work Features"
                extra_parts.append(
                    f'<div class="special-box"><b>{title}:</b><br/>'
                    f'{self._text_to_html(blk.get("content", ""))}</div>'
                )
            elif btype == "text":
                extra_parts.append(
                    f'<div class="{rtl_cls.strip()}" style="margin-left:16pt;">'
                    f'{self._text_to_html(blk.get("content", ""))}</div>'
                )

        return lead_html, "".join(extra_parts)

    # ------------------------------------------------------------------
    # HTML Assembly (Matching PrintablePaperSheet Black-and-White Layout)
    # ------------------------------------------------------------------

    def _build_header_html(
        self,
        version: PaperVersion,
        *,
        total_q_count: int,
        is_answer_key: bool,
    ) -> str:
        paper = version.paper
        school_name = (
            getattr(paper.school, "name", "INSTITUTIONAL EXAMINATION PAPER").upper()
            if paper.school
            else "INSTITUTIONAL EXAMINATION PAPER"
        )
        title = ExamPaperDocxService.clean_paper_title(
            getattr(paper, "title", "EXAMINATION PAPER"),
            subjects=getattr(paper, "subjects", []),
        )
        raw_subs = getattr(paper, "subjects", []) or []
        valid_subs = [
            str(s).strip()
            for s in raw_subs
            if s
            and not str(s).lower().endswith(".pdf")
            and "page" not in str(s).lower()
            and "---" not in str(s)
            and not re.match(r"^[a-z]{2,5}\d{1,5}$", str(s).strip(), re.I)
        ]
        subj_label = "SUBJECT" if len(valid_subs) == 1 else "SUBJECTS"
        subj_line = (
            f'<div class="subject-line">{subj_label}: {html.escape(" • ".join(valid_subs))}</div>'
            if valid_subs
            else ""
        )
        key_badge = (
            '<div class="key-banner">TEACHER ANSWER KEY &amp; MARKING SCHEME</div>'
            if is_answer_key
            else ""
        )

        friendly_set_label, _ = format_friendly_version_name(
            version.version_label,
            proficiency_tier=version.proficiency_tier,
            proficiency_label=version.proficiency_label,
            variant_index=version.variant_index,
        )
        from generation.services.language_service import get_bilingual_header_labels

        lang_code = (
            (version.constraints_used or {}).get("output_language")
            or (getattr(paper, "specifications", None) or {}).get("output_language")
            or "en"
        )
        hdr = get_bilingual_header_labels(lang_code)
        meta_html = (
            '<table class="meta-bar"><tr>'
            f'<td align="left">{html.escape(hdr["set_label"]["combined"])}: {html.escape(friendly_set_label)}</td>'
            f'<td align="center">{html.escape(hdr["total_questions"]["combined"])}: {int(total_q_count)}</td>'
            f'<td align="center">{html.escape(hdr["time_allowed"]["combined"])}: {int(paper.duration_minutes or 60)} {html.escape(hdr["minutes"]["en"])}</td>'
            f'<td align="right">{html.escape(hdr["max_marks"]["combined"])}: {int(version.total_marks or 0)}</td>'
            "</tr></table>"
        )

        inst_txt = str(getattr(paper, "instructions", "") or "").strip()
        inst_html = ""
        if inst_txt and not is_answer_key:
            inst_html = (
                '<div class="instructions-row">'
                f'<b>{html.escape(hdr["instructions_label"]["combined"].upper())}:</b> {self._text_to_html(inst_txt)}'
                "</div>"
            )

        cand_box = ""
        if not is_answer_key:
            cand_box = (
                '<table class="cand-box">'
                "<tr>"
                f'<td width="52%" align="left">{html.escape(hdr["student_name"]["combined"])}: _______________________</td>'
                f'<td width="48%" align="right">{html.escape(hdr["exam_date"]["combined"])}: _________________</td>'
                "</tr>"
                "<tr>"
                f'<td width="52%" align="left">{html.escape(hdr["roll_no"]["combined"])}: ____________________</td>'
                f'<td width="48%" align="right">{html.escape(hdr["invigilator_sig"]["combined"])}: _____________</td>'
                "</tr>"
                "</table>"
            )

        return (
            '<div class="inst-header">'
            f'<div class="school-name">{html.escape(school_name)}</div>'
            f'<div class="paper-title">{html.escape(title)}</div>'
            f"{key_badge}{meta_html}{subj_line}{inst_html}"
            "</div>"
            f"{cand_box}"
        )

    def _build_question_html(
        self,
        q: FormattedExamQuestion,
        *,
        is_answer_key: bool,
        blank_lines: int = 0,
        line_style: str = "dashed",
    ) -> str:
        parts: List[str] = []

        if getattr(q, "case_study_passage", None):
            passage_rtl = self.docx_helper._is_rtl_text(q.case_study_passage)
            p_cls = "case-box rtl" if passage_rtl else "case-box"
            hdr_lbl = (
                "مطالعہ عبارت / CASE STUDY PASSAGE:"
                if passage_rtl
                else "CASE STUDY / COMPREHENSION PASSAGE:"
            )
            parts.append(
                f'<div class="{p_cls}"><b>{hdr_lbl}</b><br/>'
                f'{self._text_to_html(q.case_study_passage)}</div>'
            )

        is_rtl = self.docx_helper._is_rtl_text(q.question_text)
        rtl_cls = " rtl" if is_rtl else ""
        marks_str = f"[{q.marks:g} {'Mark' if q.marks == 1 else 'Marks'}]"
        lead_html, extra_html = self._render_blocks_html(q.question_text, is_rtl=is_rtl)

        diag_html = ""
        if q.diagram and isinstance(q.diagram, dict):
            cap = ExamPaperDocxService.clean_academic_caption(
                q.diagram.get("title") or q.diagram.get("caption") or ""
            )
            cached = self._resolve_and_cache_diagram(q.diagram)
            if cached:
                rel_name, w_pt, h_pt = cached
                cap_html = f'<div class="diagram-caption">{self._text_to_html(cap)}</div>' if cap else ""
                diag_html = (
                    '<div class="diagram-wrap">'
                    '<table class="diagram-frame-tbl" align="center"><tr><td>'
                    f'<img src="{html.escape(rel_name)}" width="{w_pt}" height="{h_pt}"/>'
                    '</td></tr></table>'
                    f"{cap_html}</div>"
                )
            elif not is_answer_key:
                lbl = f"[Diagram: {html.escape(cap)}]" if cap else "[Diagram: Refer to attached visual figure]"
                diag_html = f'<div class="diagram-fallback">{lbl}</div>'

        opts_html = ""
        opts_en = getattr(q, "options_en", None) if isinstance(getattr(q, "options_en", None), dict) else None
        if q.options and isinstance(q.options, dict):
            keys = sorted(q.options.keys())
            is_long = any(len(str(v)) > 48 for v in q.options.values()) or bool(
                opts_en and any(str(opts_en.get(k, "")).strip() != str(q.options[k]).strip() for k in keys)
            )
            rows_html: List[str] = []

            def _opt_cell_html(opt_key: str) -> str:
                primary_val = str(q.options.get(opt_key, ""))
                primary_inner = f'<b>({html.escape(str(opt_key))})</b> {self._text_to_html(primary_val)}'
                primary_html = (
                    f'<div class="rtl" dir="rtl" style="direction:rtl;text-align:right;">{primary_inner}</div>'
                    if is_rtl
                    else primary_inner
                )
                en_val = str(opts_en.get(opt_key, "")).strip() if opts_en else ""
                if en_val and en_val != primary_val.strip():
                    return (
                        f'{primary_html}<div class="ltr" dir="ltr" style="font-size:8.4pt;color:#334155;margin-top:0.5pt;direction:ltr;text-align:left;">'
                        f'{self._text_to_html(en_val, font_size_pt=8.4)}</div>'
                    )
                return primary_html

            if is_long:
                for k in keys:
                    rows_html.append(f"<tr><td>{_opt_cell_html(k)}</td></tr>")
            else:
                for idx in range(0, len(keys), 2):
                    k1 = keys[idx]
                    c1 = _opt_cell_html(k1)
                    c2 = _opt_cell_html(keys[idx + 1]) if idx + 1 < len(keys) else ""
                    rows_html.append(f'<tr><td width="50%">{c1}</td><td width="50%">{c2}</td></tr>')
            opts_html = f'<table class="opts-table">{"".join(rows_html)}</table>'

        tail_html = ""
        if is_answer_key:
            ans_str = str(q.correct_answer or "").strip()
            ans_en_str = str(getattr(q, "correct_answer_en", "") or "").strip()
            if q.question_type == "MCQ" and q.options and ans_str in q.options:
                ans_display = f"Option ({ans_str}) — {self._text_to_html(q.options[ans_str])}"
                en_opt = str(opts_en.get(ans_str, "")).strip() if opts_en else ""
                if en_opt and en_opt != str(q.options[ans_str]).strip():
                    ans_display += (
                        f'<div class="ltr" dir="ltr" style="font-size:8.2pt;color:#334155;margin-top:1.5pt;direction:ltr;text-align:left;">'
                        f'{self._text_to_html(en_opt, font_size_pt=8.2)}</div>'
                    )
            else:
                ans_display = self._text_to_html(ans_str) or "<i>Refer to marking rubric</i>"
                if ans_en_str and ans_en_str != ans_str:
                    ans_display += (
                        f'<div class="ltr" dir="ltr" style="font-size:8.2pt;color:#334155;margin-top:1.5pt;direction:ltr;text-align:left;">'
                        f'{self._text_to_html(ans_en_str, font_size_pt=8.2)}</div>'
                    )
            meta_bits = []
            if getattr(q, "topic_name", None):
                meta_bits.append(f"Topic: {html.escape(str(q.topic_name))}")
            if getattr(q, "source_reference", None):
                meta_bits.append(f"Ref: {self._text_to_html(str(q.source_reference), font_size_pt=7.8)}")
            meta_div = (
                f'<div class="solution-meta">{" • ".join(meta_bits)}</div>'
                if meta_bits
                else ""
            )
            tail_html = (
                f'<div class="solution-box{rtl_cls}">'
                f'<b>Model Answer:</b> {ans_display}{meta_div}'
                f"</div>"
            )
        elif blank_lines > 0:
            cls_name = (
                "answer-line-solid"
                if line_style == "solid"
                else "answer-line-dashed"
            )
            tail_html = f'<div class="{cls_name}"></div>' * blank_lines

        if is_rtl:
            q_row = (
                '<table class="q-header-table"><tr>'
                f'<td class="q-marks-cell" style="text-align:left;">{html.escape(marks_str)}</td>'
                f'<td class="q-stem-cell rtl"><span class="q-num">.{q.global_question_number} </span>{lead_html}</td>'
                "</tr></table>"
            )
        else:
            q_row = (
                '<table class="q-header-table"><tr>'
                f'<td class="q-stem-cell"><span class="q-num">{q.global_question_number}. </span>{lead_html}</td>'
                f'<td class="q-marks-cell">{html.escape(marks_str)}</td>'
                "</tr></table>"
            )

        q_text_en = str(getattr(q, "question_text_en", "") or "").strip()
        en_stem_html = ""
        if q_text_en and q_text_en != str(q.question_text or "").strip():
            en_lead, en_extra = self._render_blocks_html(q_text_en, is_rtl=False)
            en_stem_html = (
                f'<div class="ltr" dir="ltr" style="font-size:9pt;color:#334155;margin-top:2pt;margin-left:14pt;direction:ltr;text-align:left;">'
                f"{en_lead}{en_extra}</div>"
            )

        parts.append(
            f'<div class="question-block">{q_row}{extra_html}{en_stem_html}{diag_html}{opts_html}{tail_html}</div>'
        )
        return "".join(parts)

    def _build_full_html(
        self,
        version: PaperVersion,
        *,
        is_answer_key: bool,
        lines_per_mark: int = 2,
        question_line_overrides: Optional[Dict[Union[str, int], int]] = None,
        line_style: str = "dashed",
    ) -> Tuple[str, str]:
        overrides = {str(k): int(v) for k, v in (question_line_overrides or {}).items()}
        sections: List[ExamSection] = self.publishing_service.compile_sections(version)
        total_q_count = sum(len(s.questions) for s in sections) or len(version.question_snapshot or [])
        paper_title = ExamPaperDocxService.clean_paper_title(
            getattr(version.paper, "title", "EXAMINATION PAPER"),
            subjects=getattr(version.paper, "subjects", []),
        )

        body_parts: List[str] = [
            self._build_header_html(
                version,
                total_q_count=total_q_count,
                is_answer_key=is_answer_key,
            )
        ]
        from generation.services.language_service import get_bilingual_header_labels

        lang_code = (
            (version.constraints_used or {}).get("output_language")
            or (getattr(version.paper, "specifications", None) or {}).get("output_language")
            or "en"
        )
        hdr = get_bilingual_header_labels(lang_code)
        sec_key_map = {
            "A": "section_a_title",
            "B": "section_b_title",
            "C": "section_c_title",
            "D": "section_d_title",
            "E": "section_e_title",
        }

        for sec in sections:
            base_sec_title = sec.title
            if hdr.get("bilingual") and sec.section_code in sec_key_map:
                reg_title = hdr[sec_key_map[sec.section_code]]["primary"]
                if reg_title not in base_sec_title:
                    base_sec_title = f"{base_sec_title} / {reg_title}"
            sec_title = f"{base_sec_title} — ANSWER KEY" if is_answer_key else base_sec_title
            sec_meta = f"[{len(sec.questions)} {'Question' if len(sec.questions) == 1 else 'Questions'} • {sec.total_marks:g} {'Mark' if sec.total_marks == 1 else 'Marks'}]"
            body_parts.append(
                '<div class="section-hdr">'
                '<table class="section-hdr-table"><tr>'
                f'<td class="section-title">{html.escape(sec_title)}</td>'
                f'<td class="section-meta">{html.escape(sec_meta)}</td>'
                "</tr></table>"
                f'<div class="section-sub">{html.escape(sec.instructions)}</div>'
                "</div>"
            )
            for q in sec.questions:
                if is_answer_key:
                    bl = 0
                else:
                    q_type_u = str(q.question_type or "").upper()
                    if str(q.question_id) in overrides:
                        bl = max(0, min(20, overrides[str(q.question_id)]))
                    elif q_type_u == "MCQ" or not q.question_type:
                        bl = 0
                    else:
                        bl = max(0, min(20, int(round(float(q.marks) * lines_per_mark))))
                body_parts.append(
                    self._build_question_html(
                        q,
                        is_answer_key=is_answer_key,
                        blank_lines=bl,
                        line_style=line_style,
                    )
                )

        end_lbl = (
            f"*** {hdr['end_of_answer_key']['combined']} ***"
            if is_answer_key
            else f"*** {hdr['end_of_paper']['combined']} ***"
        )
        body_parts.append(f'<div class="end-marker">{end_lbl}</div>')
        full_html = (
            f"<!DOCTYPE html><html><head><style>{PDF_BASE_CSS}</style></head>"
            f"<body>{''.join(body_parts)}</body></html>"
        )
        return paper_title, full_html

    def _render_html_to_pdf_file(
        self,
        html_str: str,
        *,
        header_title: str,
        dest_path: str,
    ) -> None:
        """
        Render Story HTML directly to a temporary PDF file on disk, add consistent running
        headers (`TITLE` left / `Question Generation System` right) & centered `Page X of Y`
        footers across ALL pages, subset fonts to ~30 KB, and write to `dest_path`.
        """
        archive = pymupdf.Archive(self.asset_dir) if (self.asset_dir and os.path.isdir(self.asset_dir)) else None
        story = pymupdf.Story(html=html_str, archive=archive) if archive else pymupdf.Story(html=html_str)

        mediabox = pymupdf.paper_rect("a4")  # 595 x 842 pt
        content_rect = pymupdf.Rect(40, 48, mediabox.width - 40, mediabox.height - 42)

        fd, raw_tmp = tempfile.mkstemp(prefix="qgs_raw_pdf_", suffix=".pdf")
        os.close(fd)
        writer = None
        doc = None
        try:
            writer = pymupdf.DocumentWriter(raw_tmp)
            more = 1
            while more:
                dev = writer.begin_page(mediabox)
                more, _ = story.place(content_rect)
                story.draw(dev, pymupdf.Matrix(1, 1))
                writer.end_page()
            writer.close()
            writer = None

            doc = pymupdf.open(raw_tmp)
            total_pages = len(doc)
            hdr_left = header_title.upper()[:64]
            hdr_right = "Question Generation System"

            for p_idx, page in enumerate(doc):
                w = page.rect.width
                h = page.rect.height

                page.insert_text(
                    pymupdf.Point(40, 26),
                    hdr_left,
                    fontsize=7.8,
                    color=(0.22, 0.25, 0.32),
                )
                page.insert_text(
                    pymupdf.Point(w - 40 - len(hdr_right) * 4.2, 26),
                    hdr_right,
                    fontsize=7.8,
                    color=(0.42, 0.45, 0.50),
                )
                page.draw_line(
                    pymupdf.Point(40, 33),
                    pymupdf.Point(w - 40, 33),
                    color=(0.82, 0.84, 0.86),
                    width=0.5,
                )

                footer_text = f"Page {p_idx + 1} of {total_pages}"
                page.draw_line(
                    pymupdf.Point(40, h - 28),
                    pymupdf.Point(w - 40, h - 28),
                    color=(0.90, 0.91, 0.92),
                    width=0.5,
                )
                page.insert_text(
                    pymupdf.Point((w / 2.0) - (len(footer_text) * 2.1), h - 16),
                    footer_text,
                    fontsize=8.0,
                    color=(0.42, 0.45, 0.50),
                )

            try:
                doc.subset_fonts()
            except Exception as sub_err:
                logger.debug(f"Font subsetting skipped cleanly: {sub_err}")

            doc.save(dest_path, garbage=4, deflate=True)
        finally:
            if writer is not None:
                try:
                    writer.close()
                except Exception:
                    pass
            if doc is not None:
                try:
                    doc.close()
                except Exception:
                    pass
            if os.path.exists(raw_tmp):
                try:
                    os.remove(raw_tmp)
                except OSError:
                    pass

    # ------------------------------------------------------------------
    # Public Export Entry Points
    # ------------------------------------------------------------------

    def generate_student_paper_to_file(
        self,
        version: PaperVersion,
        dest_path: str,
        *,
        lines_per_mark: int = 2,
        question_line_overrides: Optional[Dict[Union[str, int], int]] = None,
        line_style: str = "dashed",
    ) -> None:
        title, html_str = self._build_full_html(
            version,
            is_answer_key=False,
            lines_per_mark=lines_per_mark,
            question_line_overrides=question_line_overrides,
            line_style=line_style,
        )
        self._render_html_to_pdf_file(
            html_str,
            header_title=title,
            dest_path=dest_path,
        )

    def generate_answer_key_to_file(
        self,
        version: PaperVersion,
        dest_path: str,
    ) -> None:
        title, html_str = self._build_full_html(
            version,
            is_answer_key=True,
        )
        self._render_html_to_pdf_file(
            html_str,
            header_title=f"{title} — ANSWER KEY",
            dest_path=dest_path,
        )

    def generate_student_paper(
        self,
        version: PaperVersion,
        *,
        lines_per_mark: int = 2,
        question_line_overrides: Optional[Dict[Union[str, int], int]] = None,
        line_style: str = "dashed",
    ) -> io.BytesIO:
        fd, tmp_pdf = tempfile.mkstemp(prefix="qgs_single_paper_", suffix=".pdf")
        os.close(fd)
        try:
            self.generate_student_paper_to_file(
                version,
                tmp_pdf,
                lines_per_mark=lines_per_mark,
                question_line_overrides=question_line_overrides,
                line_style=line_style,
            )
            with open(tmp_pdf, "rb") as f:
                return io.BytesIO(f.read())
        finally:
            if os.path.exists(tmp_pdf):
                try:
                    os.remove(tmp_pdf)
                except OSError:
                    pass
            if self._owns_asset_dir:
                self.cleanup_assets()
            gc.collect()

    def generate_answer_key(self, version: PaperVersion) -> io.BytesIO:
        fd, tmp_pdf = tempfile.mkstemp(prefix="qgs_single_key_", suffix=".pdf")
        os.close(fd)
        try:
            self.generate_answer_key_to_file(version, tmp_pdf)
            with open(tmp_pdf, "rb") as f:
                return io.BytesIO(f.read())
        finally:
            if os.path.exists(tmp_pdf):
                try:
                    os.remove(tmp_pdf)
                except OSError:
                    pass
            if self._owns_asset_dir:
                self.cleanup_assets()
            gc.collect()
