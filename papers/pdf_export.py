"""
Ultra-Low-RAM Examination Paper & Answer Key PDF Generator (PyMuPDF Story).

Generates board-grade A4 examination question papers and teacher answer keys as PDF
directly in Python with full Unicode shaping (English, Hindi/Sanskrit Devanagari,
Urdu/Arabic RTL, Math symbols, tables, code blocks, SMILES/cladograms, and diagrams).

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


PDF_BASE_CSS = """
* {
    box-sizing: border-box;
}
body {
    font-size: 9.8pt;
    line-height: 1.42;
    color: #1e293b;
    margin: 0;
    padding: 0;
}
.inst-header {
    text-align: center;
    border-bottom: 1.5pt solid #1e293b;
    padding-bottom: 8pt;
    margin-bottom: 8pt;
}
.school-name {
    font-size: 13.5pt;
    font-weight: bold;
    color: #0f172a;
    letter-spacing: 0.4pt;
    margin: 0 0 2pt 0;
}
.paper-title {
    font-size: 11.5pt;
    font-weight: bold;
    color: #1f4d3a;
    margin: 0 0 3pt 0;
}
.key-banner {
    display: inline-block;
    background-color: #ecfdf5;
    border: 1pt solid #15803d;
    color: #15803d;
    font-size: 8.5pt;
    font-weight: bold;
    padding: 2pt 8pt;
    margin: 2pt 0 4pt 0;
}
.meta-row {
    font-size: 8.5pt;
    color: #334155;
    margin-top: 2pt;
}
.meta-table {
    width: 100%;
    border-collapse: collapse;
    margin-top: 4pt;
    margin-bottom: 6pt;
    font-size: 8.5pt;
}
.meta-table td {
    border: 0.6pt solid #cbd5e1;
    padding: 4pt 6pt;
    background-color: #f8fafc;
}
.instructions-box {
    border: 0.6pt solid #cbd5e1;
    background-color: #f8fafc;
    padding: 6pt 8pt;
    margin: 6pt 0 8pt 0;
    font-size: 8.5pt;
    color: #334155;
}
.instructions-title {
    font-weight: bold;
    color: #0f172a;
    margin-bottom: 2pt;
}
.section-hdr {
    background-color: #f1f5f9;
    border-left: 3pt solid #1f4d3a;
    padding: 5pt 8pt;
    margin: 10pt 0 6pt 0;
    page-break-after: avoid;
}
.section-title {
    font-size: 10.5pt;
    font-weight: bold;
    color: #0f172a;
    margin: 0;
}
.section-sub {
    font-size: 8.2pt;
    color: #475569;
    margin: 2pt 0 0 0;
}
.case-box {
    border: 0.6pt solid #94a3b8;
    background-color: #f8fafc;
    padding: 6pt 8pt;
    margin: 6pt 0 5pt 0;
    font-size: 9pt;
    color: #1e293b;
}
.question-block {
    margin: 6pt 0 7pt 0;
    page-break-inside: avoid;
}
.q-stem {
    margin: 0 0 3pt 0;
}
.q-num {
    font-weight: bold;
    color: #0f172a;
}
.q-marks {
    font-weight: bold;
    font-size: 8.5pt;
    color: #4338ca;
}
.diagram-wrap {
    text-align: center;
    margin: 5pt 0 5pt 0;
    page-break-inside: avoid;
}
.diagram-caption {
    font-size: 8pt;
    font-style: italic;
    color: #64748b;
    margin-top: 2pt;
}
.diagram-fallback {
    font-size: 8.5pt;
    font-style: italic;
    color: #4338ca;
    text-align: center;
    margin: 3pt 0;
}
.opts-table {
    width: 100%;
    border-collapse: collapse;
    margin: 2pt 0 3pt 14pt;
}
.opts-table td {
    padding: 1.5pt 8pt 1.5pt 0;
    vertical-align: top;
    font-size: 9.2pt;
    border: none;
}
.data-table {
    width: 96%;
    border-collapse: collapse;
    margin: 4pt 0 5pt 12pt;
    font-size: 8.3pt;
}
.data-table th {
    background-color: #f1f5f9;
    border: 0.6pt solid #94a3b8;
    padding: 3pt 5pt;
    font-weight: bold;
    color: #0f172a;
}
.data-table td {
    border: 0.5pt solid #cbd5e1;
    padding: 2.5pt 5pt;
}
.special-box {
    border: 0.6pt solid #cbd5e1;
    background-color: #f8fafc;
    padding: 5pt 8pt;
    margin: 4pt 0 4pt 12pt;
    font-size: 8.5pt;
}
.code-box {
    border: 0.6pt solid #cbd5e1;
    background-color: #f1f5f9;
    padding: 5pt 7pt;
    margin: 4pt 0 4pt 12pt;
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
    border-bottom: 0.7pt dotted #cbd5e1;
    height: 15pt;
    margin-left: 16pt;
    margin-bottom: 2pt;
}
.solution-box {
    border-left: 2.5pt solid #15803d;
    background-color: #f0fdf4;
    padding: 4pt 7pt;
    margin: 3pt 0 4pt 12pt;
    font-size: 9pt;
    color: #14532d;
}
.solution-meta {
    font-size: 7.8pt;
    color: #64748b;
    margin-top: 2pt;
}
.end-marker {
    text-align: center;
    font-size: 8.5pt;
    font-weight: bold;
    color: #64748b;
    border-top: 0.6pt solid #cbd5e1;
    padding-top: 6pt;
    margin-top: 14pt;
}
.rtl {
    direction: rtl;
    text-align: right;
}
"""


class ExamPaperPdfService:
    """
    Memory-safe HTML->PDF generator built on PyMuPDF Story + DocumentWriter.
    Can share an asset directory cache across bulk ZIP exports to keep RAM usage flat.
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

        s = re.sub(r"\\(?:text|mathrm|mathbf|ce)\{([^}]+)\}", r"\1", s)
        s = re.sub(r"\\frac\{([^{}]+)\}\{([^{}]+)\}", r"(\1 / \2)", s)
        s = re.sub(r"\\sqrt\{([^{}]+)\}", r"√(\1)", s)
        s = re.sub(r"\\sqrt\s*([a-zA-Z0-9])", r"√\1", s)

        for sym, repl in GREEK_SYMBOLS.items():
            s = re.sub(re.escape(sym) + r"(?![a-zA-Z])", repl, s)
        for op, repl in MATH_OPERATORS:
            s = re.sub(re.escape(op) + r"(?![a-zA-Z])", repl, s)

        s = re.sub(r"\\[,;!]|\\quad|\\qquad", " ", s)
        s = s.replace(r"\{", "{").replace(r"\}", "}")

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
        return "".join(parts)

    @classmethod
    def _text_to_html(cls, text: Any) -> str:
        if text is None:
            return ""
        text_str = str(text)
        tokens = re.split(
            r"(\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\$[^\$\n]+?\$|\\\([^\)]+?\\\))",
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
                out.append(f"<i>{cls._math_token_to_html(token)}</i>")
            elif "\\" in token and re.search(r"\\[a-zA-Z]{2,}", token):
                out.append(cls._math_token_to_html(token))
            else:
                out.append(html.escape(token).replace("\n", "<br/>"))
        return "".join(out)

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
        width_pt = 260
        height_pt = 160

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
                        height_pt = 175
                        width_pt = max(60, int(round(height_pt * aspect)))
                    elif aspect > 2.4:
                        width_pt = 320
                        height_pt = max(45, int(round(width_pt / aspect)))
                    else:
                        width_pt = 250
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
                    f'<div class="{rtl_cls.strip()}" style="margin-left:14pt;">'
                    f'{self._text_to_html(blk.get("content", ""))}</div>'
                )

        return lead_html, "".join(extra_parts)

    # ------------------------------------------------------------------
    # HTML Assembly (Student Question Paper & Teacher Answer Key)
    # ------------------------------------------------------------------

    def _build_header_html(self, version: PaperVersion, *, is_answer_key: bool) -> str:
        paper = version.paper
        school_name = (
            getattr(paper.school, "name", "ACADEMIC INSTITUTION").upper()
            if paper.school
            else "ACADEMIC INSTITUTION"
        )
        title = ExamPaperDocxService.clean_paper_title(
            getattr(paper, "title", "EXAMINATION PAPER"),
            subjects=getattr(paper, "subjects", []),
        )
        tier_part = (
            f"Tier #{version.proficiency_tier} ({version.proficiency_label}) • "
            if version.proficiency_tier
            else ""
        )
        raw_subs = getattr(paper, "subjects", []) or []
        valid_subs = [
            s for s in raw_subs
            if s and not re.match(r"^[a-zA-Z]{2,5}\d{1,5}$", str(s).strip())
            and not str(s).lower().endswith(".pdf")
        ]
        subj_line = f"Subject(s): {html.escape(', '.join(valid_subs))} • " if valid_subs else ""
        key_badge = (
            '<div class="key-banner">TEACHER ANSWER KEY &amp; MARKING SCHEME</div>'
            if is_answer_key
            else ""
        )

        meta_html = (
            f'<div class="meta-row">'
            f"{subj_line}{html.escape(tier_part)}Set {html.escape(str(version.version_label))} • "
            f"Time Allowed: {int(paper.duration_minutes)} Mins • "
            f"Maximum Marks: {int(version.total_marks)}"
            f"</div>"
        )

        cand_box = ""
        inst_box = ""
        if not is_answer_key:
            cand_box = (
                '<table class="meta-table"><tr>'
                '<td width="38%"><b>Name:</b> _______________________</td>'
                '<td width="20%"><b>Roll No:</b> _________</td>'
                '<td width="24%"><b>Class/Sec:</b> __________</td>'
                '<td width="18%"><b>Date:</b> ________</td>'
                "</tr></table>"
            )
            inst_txt = str(getattr(paper, "instructions", "") or "").strip()
            if inst_txt:
                inst_box = (
                    '<div class="instructions-box">'
                    '<div class="instructions-title">General Instructions:</div>'
                    f'{self._text_to_html(inst_txt)}'
                    "</div>"
                )

        return (
            f'<div class="inst-header">'
            f'<div class="school-name">{html.escape(school_name)}</div>'
            f'<div class="paper-title">{html.escape(title)}</div>'
            f"{key_badge}{meta_html}"
            f"</div>"
            f"{cand_box}{inst_box}"
        )

    def _build_question_html(
        self,
        q: FormattedExamQuestion,
        *,
        is_answer_key: bool,
        blank_lines: int = 0,
        line_style: str = "dotted",
    ) -> str:
        parts: List[str] = []

        if getattr(q, "case_study_passage", None):
            passage_rtl = self.docx_helper._is_rtl_text(q.case_study_passage)
            p_cls = "case-box rtl" if passage_rtl else "case-box"
            parts.append(
                f'<div class="{p_cls}"><b>Case Study / Reading Passage:</b><br/>'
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
                cap_html = f'<div class="diagram-caption">{html.escape(cap)}</div>' if cap else ""
                diag_html = (
                    f'<div class="diagram-wrap">'
                    f'<img src="{html.escape(rel_name)}" width="{w_pt}" height="{h_pt}"/>'
                    f"{cap_html}</div>"
                )
            elif not is_answer_key:
                lbl = f"[Diagram: {html.escape(cap)}]" if cap else "[Diagram: Refer to attached visual figure]"
                diag_html = f'<div class="diagram-fallback">{lbl}</div>'

        opts_html = ""
        if q.options and isinstance(q.options, dict):
            keys = sorted(q.options.keys())
            is_long = any(len(str(v)) > 48 for v in q.options.values())
            rows_html: List[str] = []
            if is_long:
                for k in keys:
                    v_html = self._text_to_html(q.options[k])
                    rows_html.append(f'<tr><td><b>({html.escape(str(k))})</b> {v_html}</td></tr>')
            else:
                for idx in range(0, len(keys), 2):
                    k1 = keys[idx]
                    c1 = f'<b>({html.escape(str(k1))})</b> {self._text_to_html(q.options[k1])}'
                    c2 = ""
                    if idx + 1 < len(keys):
                        k2 = keys[idx + 1]
                        c2 = f'<b>({html.escape(str(k2))})</b> {self._text_to_html(q.options[k2])}'
                    rows_html.append(f'<tr><td width="50%">{c1}</td><td width="50%">{c2}</td></tr>')
            opts_html = f'<table class="opts-table{rtl_cls}">{"".join(rows_html)}</table>'

        tail_html = ""
        if is_answer_key:
            ans_str = str(q.correct_answer or "").strip()
            if q.question_type == "MCQ" and q.options and ans_str in q.options:
                ans_display = f"Option ({ans_str}) — {self._text_to_html(q.options[ans_str])}"
            else:
                ans_display = self._text_to_html(ans_str) or "<i>Refer to marking rubric</i>"
            meta_bits = []
            if getattr(q, "topic_name", None):
                meta_bits.append(f"Topic: {html.escape(str(q.topic_name))}")
            if getattr(q, "source_reference", None):
                meta_bits.append(f"Ref: {html.escape(str(q.source_reference))}")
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
                else ("answer-line-dashed" if line_style == "dashed" else "answer-line-dotted")
            )
            tail_html = f'<div class="{cls_name}"></div>' * blank_lines

        q_stem = (
            f'<div class="q-stem{rtl_cls}">'
            f'<span class="q-num">Q{q.global_question_number}. </span>'
            f"{lead_html} "
            f'<span class="q-marks">{html.escape(marks_str)}</span>'
            f"</div>"
        )
        parts.append(
            f'<div class="question-block">{q_stem}{extra_html}{diag_html}{opts_html}{tail_html}</div>'
        )
        return "".join(parts)

    def _build_full_html(
        self,
        version: PaperVersion,
        *,
        is_answer_key: bool,
        lines_per_mark: int = 2,
        question_line_overrides: Optional[Dict[Union[str, int], int]] = None,
        line_style: str = "dotted",
    ) -> Tuple[str, str]:
        overrides = {str(k): int(v) for k, v in (question_line_overrides or {}).items()}
        sections: List[ExamSection] = self.publishing_service.compile_sections(version)
        paper_title = ExamPaperDocxService.clean_paper_title(
            getattr(version.paper, "title", "EXAMINATION PAPER"),
            subjects=getattr(version.paper, "subjects", []),
        )

        body_parts: List[str] = [self._build_header_html(version, is_answer_key=is_answer_key)]
        for sec in sections:
            sec_title = f"{sec.title} (Answer Key)" if is_answer_key else sec.title
            body_parts.append(
                f'<div class="section-hdr">'
                f'<div class="section-title">{html.escape(sec_title)} — [{sec.total_marks:g} Marks]</div>'
                f'<div class="section-sub">{html.escape(sec.instructions)}</div>'
                f"</div>"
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

        end_lbl = "*** END OF ANSWER KEY ***" if is_answer_key else "*** END OF QUESTION PAPER ***"
        body_parts.append(f'<div class="end-marker">{end_lbl}</div>')
        full_html = f"<!DOCTYPE html><html><head><style>{PDF_BASE_CSS}</style></head><body>{''.join(body_parts)}</body></html>"
        return paper_title, full_html

    def _render_html_to_pdf_file(
        self,
        html_str: str,
        *,
        header_title: str,
        set_label: str,
        dest_path: str,
    ) -> None:
        """
        Render Story HTML directly to a temporary PDF file on disk, add clean page numbers
        and running headers, subset fonts cleanly to ~30 KB, and write to `dest_path`.
        Peak RAM stay minimal (~3-5 MB even for large exam papers).
        """
        archive = pymupdf.Archive(self.asset_dir) if (self.asset_dir and os.path.isdir(self.asset_dir)) else None
        story = pymupdf.Story(html=html_str, archive=archive) if archive else pymupdf.Story(html=html_str)

        mediabox = pymupdf.paper_rect("a4")  # 595 x 842 pt
        content_rect = pymupdf.Rect(38, 42, mediabox.width - 38, mediabox.height - 38)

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
            hdr_left = header_title.upper()[:58]
            hdr_right = f"Set {set_label}" if set_label else "Question Generation System"

            for p_idx, page in enumerate(doc):
                w = page.rect.width
                h = page.rect.height
                if p_idx > 0:
                    page.insert_text(
                        pymupdf.Point(38, 26),
                        hdr_left,
                        fontsize=7.5,
                        color=(0.30, 0.35, 0.42),
                    )
                    page.insert_text(
                        pymupdf.Point(w - 38 - len(hdr_right) * 4.1, 26),
                        hdr_right,
                        fontsize=7.5,
                        color=(0.42, 0.46, 0.52),
                    )
                    page.draw_line(
                        pymupdf.Point(38, 32),
                        pymupdf.Point(w - 38, 32),
                        color=(0.82, 0.85, 0.88),
                        width=0.5,
                    )

                footer_text = f"Page {p_idx + 1} of {total_pages}"
                page.draw_line(
                    pymupdf.Point(38, h - 28),
                    pymupdf.Point(w - 38, h - 28),
                    color=(0.89, 0.91, 0.93),
                    width=0.5,
                )
                page.insert_text(
                    pymupdf.Point((w / 2.0) - (len(footer_text) * 2.1), h - 16),
                    footer_text,
                    fontsize=8.0,
                    color=(0.42, 0.46, 0.52),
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
        line_style: str = "dotted",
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
            set_label=str(version.version_label),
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
            set_label=str(version.version_label),
            dest_path=dest_path,
        )

    def generate_student_paper(
        self,
        version: PaperVersion,
        *,
        lines_per_mark: int = 2,
        question_line_overrides: Optional[Dict[Union[str, int], int]] = None,
        line_style: str = "dotted",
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
