"""
Word (.docx) exporter for PYQ Trend Analysis & Topic Summary Notes.

Reuses A4 sizing, running header/footer XML, and LaTeX-to-Word math typography
helpers from `papers.docx_export.ExamPaperDocxService`.
"""

from __future__ import annotations

import io
from typing import Any, Dict, List

import docx
import requests
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from docx.shared import Inches, Pt, RGBColor

from papers.docx_export import ExamPaperDocxService
from pyq.models import PyqAnalysisReport


def build_pyq_notes_docx(report: PyqAnalysisReport) -> bytes:
    """Render a PyqAnalysisReport as an A4 Microsoft Word (.docx) revision guide."""
    doc = docx.Document()
    docx_helper = ExamPaperDocxService()

    clean_title = (report.title or f"Class {report.standard} {report.subject} Revision Notes").strip()
    docx_helper._configure_page_layout(doc, title=clean_title)

    # Institutional / Revision Banner
    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_p.paragraph_format.space_after = Pt(2)
    r_title = title_p.add_run(clean_title.upper())
    r_title.bold = True
    r_title.font.size = Pt(15)
    r_title.font.color.rgb = RGBColor(0x11, 0x11, 0x11)

    years_str = ", ".join(str(y) for y in (report.years_covered or [])) or "Recent Papers"
    meta_p = doc.add_paragraph()
    meta_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    meta_p.paragraph_format.space_after = Pt(8)
    grounding_label = "Textbook-Grounded Notes" if report.textbook_enriched else "PYQ-Synthesized Notes"
    r_meta = meta_p.add_run(
        f"{report.board} • Class {report.standard} • {report.subject} ({report.medium}) • "
        f"{report.papers_analyzed_count} Papers ({years_str}) • {grounding_label}"
    )
    r_meta.font.size = Pt(9.5)
    r_meta.font.color.rgb = RGBColor(0x47, 0x55, 0x69)

    # 1. Topic Frequency & Marks Weightage Table
    topic_stats: List[Dict[str, Any]] = list(report.topic_stats_json or [])
    if topic_stats:
        h_tbl = doc.add_paragraph()
        h_tbl.paragraph_format.space_before = Pt(4)
        h_tbl.paragraph_format.space_after = Pt(4)
        rh = h_tbl.add_run("TOPIC REPEAT FREQUENCY & WEIGHTAGE")
        rh.bold = True
        rh.font.size = Pt(11)
        rh.font.color.rgb = RGBColor(0x1F, 0x4D, 0x3A)

        table = doc.add_table(rows=1, cols=5)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.style = "Table Grid"
        headers = ["Topic", "Priority", "Years Asked", "Questions", "Total Marks (%)"]
        col_widths = [Inches(2.85), Inches(0.85), Inches(1.45), Inches(0.85), Inches(1.17)]
        hdr_cells = table.rows[0].cells
        for idx, text in enumerate(headers):
            hdr_cells[idx].width = col_widths[idx]
            hdr_cells[idx]._tc.get_or_add_tcPr().append(
                parse_xml(f'<w:shd {nsdecls("w")} w:fill="1F4D3A"/>')
            )
            p = hdr_cells[idx].paragraphs[0]
            run = p.add_run(text)
            run.bold = True
            run.font.size = Pt(8.5)
            run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

        for t in topic_stats[:15]:
            row = table.add_row().cells
            yrs = ", ".join(str(y) for y in (t.get("years_appeared") or []))
            vals = [
                str(t.get("topic_name") or ""),
                str(t.get("priority") or "MEDIUM"),
                f"{t.get('repeat_years_count', 1)}x ({yrs})",
                str(t.get("question_count") or 0),
                f"{t.get('total_marks', 0)} ({t.get('weightage_percent', 0)}%)",
            ]
            for idx, val in enumerate(vals):
                row[idx].width = col_widths[idx]
                p = row[idx].paragraphs[0]
                run = p.add_run(val)
                run.font.size = Pt(8.5)

    # 2. Topic-Wise Summary Notes & Key Points
    notes: List[Dict[str, Any]] = list(report.summary_notes_json or [])
    if notes:
        h_notes = doc.add_paragraph()
        h_notes.paragraph_format.space_before = Pt(12)
        h_notes.paragraph_format.space_after = Pt(4)
        rn = h_notes.add_run("HIGH-YIELD REVISION SUMMARY NOTES")
        rn.bold = True
        rn.font.size = Pt(11.5)
        rn.font.color.rgb = RGBColor(0x1F, 0x4D, 0x3A)

    for idx, note in enumerate(notes, start=1):
        # Topic Header Banner
        banner_tbl = doc.add_table(rows=1, cols=1)
        banner_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        cell = banner_tbl.rows[0].cells[0]
        cell.width = Inches(7.17)
        cell._tc.get_or_add_tcPr().append(
            parse_xml(f'<w:shd {nsdecls("w")} w:fill="F1F5F9"/>')
        )
        bp = cell.paragraphs[0]
        bp.paragraph_format.keep_with_next = True
        bp.paragraph_format.space_before = Pt(2)
        bp.paragraph_format.space_after = Pt(2)
        r_top = bp.add_run(
            f"{idx}. {note.get('topic_name', '')}  "
            f"[{note.get('priority', 'MEDIUM')} PRIORITY • Asked {note.get('repeat_years_count', 1)}x • "
            f"{note.get('weightage_percent', 0)}% weightage]"
        )
        r_top.bold = True
        r_top.font.size = Pt(10)
        r_top.font.color.rgb = RGBColor(0x11, 0x11, 0x11)

        if note.get("overview"):
            op = doc.add_paragraph()
            op.paragraph_format.space_before = Pt(4)
            op.paragraph_format.space_after = Pt(3)
            docx_helper._add_math_runs(op, str(note["overview"]), font_size=Pt(9.5))

        def _add_bullet_group(heading: str, items: List[str]):
            if not items:
                return
            hp = doc.add_paragraph()
            hp.paragraph_format.space_before = Pt(3)
            hp.paragraph_format.space_after = Pt(1)
            hp.paragraph_format.keep_with_next = True
            hr = hp.add_run(heading)
            hr.bold = True
            hr.font.size = Pt(9.5)
            hr.font.color.rgb = RGBColor(0x1F, 0x4D, 0x3A)
            for item_text in items:
                ip = doc.add_paragraph()
                ip.paragraph_format.left_indent = Inches(0.22)
                ip.paragraph_format.space_after = Pt(2)
                bullet_run = ip.add_run("• ")
                bullet_run.bold = True
                bullet_run.font.size = Pt(9.5)
                docx_helper._add_math_runs(ip, str(item_text), font_size=Pt(9.5))

        _add_bullet_group("Key Points & Definitions:", list(note.get("key_points") or []))
        _add_bullet_group("Must-Know Formulas & Equations:", list(note.get("must_know_formulas") or []))
        _add_bullet_group("Repeated Question Patterns:", list(note.get("common_question_patterns") or []))
        _add_bullet_group("Exam Tips:", list(note.get("exam_tips") or []))

        visual_aids = list(note.get("visual_aids") or [])
        if visual_aids:
            vh = doc.add_paragraph()
            vh.paragraph_format.space_before = Pt(3)
            vh.paragraph_format.space_after = Pt(2)
            vh.paragraph_format.keep_with_next = True
            vr = vh.add_run("Key Diagrams & Reference Visuals:")
            vr.bold = True
            vr.font.size = Pt(9.5)
            vr.font.color.rgb = RGBColor(0x1F, 0x4D, 0x3A)
            for va in visual_aids[:2]:
                v_url = str(va.get("url") or "").strip()
                v_cap = str(va.get("caption") or "Reference diagram").strip()
                if not v_url:
                    continue
                embedded = False
                try:
                    resp = requests.get(v_url, timeout=8)
                    if resp.status_code == 200 and len(resp.content) > 500:
                        img_p = doc.add_paragraph()
                        img_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        img_p.paragraph_format.space_after = Pt(2)
                        img_p.add_run().add_picture(io.BytesIO(resp.content), width=Inches(3.6))
                        embedded = True
                except Exception:
                    pass
                cap_p = doc.add_paragraph()
                cap_p.alignment = WD_ALIGN_PARAGRAPH.CENTER if embedded else WD_ALIGN_PARAGRAPH.LEFT
                cap_p.paragraph_format.space_after = Pt(4)
                cap_run = cap_p.add_run(f"Figure: {v_cap}" if embedded else f"Figure: {v_cap} ({v_url})")
                cap_run.italic = True
                cap_run.font.size = Pt(8.5)
                cap_run.font.color.rgb = RGBColor(0x47, 0x55, 0x69)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
