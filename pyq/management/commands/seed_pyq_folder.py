"""
Bulk CLI seeder for Past Year Question Papers (zero binary storage).

Expected folder layout (flexible 4-level or 5-level):
  <root_dir>/<Board>/<Standard>/<Subject>/<Medium>/<Year_or_Filename>.pdf
or:
  <root_dir>/<Board>/<Standard>/<Subject>/<Year_or_Filename>.pdf  (defaults Medium=English)

Example:
  pyq_seed/CBSE/10/Science/English/2023.pdf
  pyq_seed/GSEB/12/Physics/Gujarati/2024_March.pdf

Extracts structured questions JSON into PastPaperDocument, skips duplicate hashes,
and optionally generates PyqAnalysisReport summaries automatically (--auto-analyze).
"""

from __future__ import annotations

import os
import re
from collections import defaultdict
from pathlib import Path
from typing import Optional

from django.core.management.base import BaseCommand, CommandError

from pyq.models import PastPaperDocument, PyqAnalysisReport, PyqReportStatus, PyqSourceType
from pyq.services import analyze_past_papers, extract_past_paper_from_bytes
from schools.models import School


class Command(BaseCommand):
    help = "Bulk-extract past year question papers from a folder into JSON stock (no PDFs stored)."

    def add_arguments(self, parser):
        parser.add_argument("root_dir", type=str, help="Path to root folder containing past papers.")
        parser.add_argument(
            "--school-id",
            type=int,
            default=None,
            help="Optional School ID to scope papers to. Omit for Global Board Stock.",
        )
        parser.add_argument(
            "--auto-analyze",
            action="store_true",
            help="Automatically generate/refresh PyqAnalysisReport for each (board, standard, subject, medium).",
        )

    def handle(self, *args, **options):
        root = Path(options["root_dir"]).expanduser().resolve()
        if not root.exists() or not root.is_dir():
            raise CommandError(f"Directory does not exist: {root}")

        school: Optional[School] = None
        if options["school_id"] is not None:
            school = School.objects.filter(pk=options["school_id"]).first()
            if not school:
                raise CommandError(f"School #{options['school_id']} not found.")

        source_type = PyqSourceType.SCHOOL_UPLOAD if school else PyqSourceType.GLOBAL_SEED
        supported_exts = {".pdf", ".docx", ".txt"}
        created_count = 0
        skipped_count = 0
        groups_touched: set[tuple[str, int, str, str]] = set()

        for file_path in sorted(root.rglob("*")):
            if not file_path.is_file() or file_path.suffix.lower() not in supported_exts:
                continue

            rel_parts = file_path.relative_to(root).parts
            if len(rel_parts) >= 5:
                board, std_raw, subject, medium = rel_parts[0], rel_parts[1], rel_parts[2], rel_parts[3]
            elif len(rel_parts) == 4:
                board, std_raw, subject = rel_parts[0], rel_parts[1], rel_parts[2]
                medium = "English"
            elif len(rel_parts) == 3:
                board, std_raw, subject = "CBSE", rel_parts[0], rel_parts[1]
                medium = "English"
            else:
                self.stdout.write(self.style.WARNING(f"Skipping shallow path: {file_path}"))
                continue

            m_std = re.search(r"\d+", std_raw)
            standard = int(m_std.group(0)) if m_std else 10
            m_yr = re.search(r"(20[0-2]\d|199\d)", file_path.stem)
            exam_year = int(m_yr.group(1)) if m_yr else 2024

            raw_bytes = file_path.read_bytes()
            extracted = extract_past_paper_from_bytes(
                raw_bytes,
                file_path.name,
                board=board,
                standard=standard,
                subject=subject,
                medium=medium,
                exam_year=exam_year,
            )

            c_hash = extracted.get("content_hash") or ""
            if c_hash and PastPaperDocument.objects.filter(school=school, content_hash=c_hash).exists():
                skipped_count += 1
                self.stdout.write(f"  [SKIP duplicate] {file_path.name}")
                continue

            title = f"{board} Class {standard} {subject} ({exam_year})"
            PastPaperDocument.objects.create(
                school=school,
                source_type=source_type,
                title=title[:255],
                board=board,
                standard=standard,
                subject=subject,
                medium=medium,
                exam_year=exam_year,
                content_hash=c_hash,
                questions_json=extracted["questions"],
                question_count=extracted["question_count"],
                total_marks=extracted["total_marks"],
                extraction_metadata=extracted["extraction_metadata"],
            )
            created_count += 1
            groups_touched.add((board, standard, subject, medium))
            self.stdout.write(
                self.style.SUCCESS(
                    f"  [OK] {title} -> {extracted['question_count']} Qs ({extracted['total_marks']}M)"
                )
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Done. Created={created_count}, SkippedDuplicates={skipped_count}."
            )
        )

        if options["auto_analyze"] and groups_touched:
            for board, standard, subject, medium in sorted(groups_touched):
                docs = list(
                    PastPaperDocument.objects.filter(
                        school=school,
                        board__iexact=board,
                        standard=standard,
                        subject__iexact=subject,
                        medium__iexact=medium,
                    ).order_by("-exam_year")
                )
                if not docs:
                    continue
                res = analyze_past_papers(
                    docs,
                    board=board,
                    standard=standard,
                    subject=subject,
                    medium=medium,
                    school_id=school.id if school else None,
                    enrich_with_textbook=True,
                )
                yrs = res["years_covered"]
                yrs_lbl = f"{yrs[0]}–{yrs[-1]}" if len(yrs) > 1 else (str(yrs[0]) if yrs else "PYQ")
                PyqAnalysisReport.objects.create(
                    school=school,
                    title=f"{board} Class {standard} {subject} ({yrs_lbl}) Revision Notes"[:255],
                    board=board,
                    standard=standard,
                    subject=subject,
                    medium=medium,
                    include_global_stock=(school is None),
                    textbook_enriched=res["textbook_enriched"],
                    matched_textbook_titles=res["matched_textbook_titles"],
                    paper_ids=res["paper_ids"],
                    years_covered=yrs,
                    papers_analyzed_count=res["papers_analyzed_count"],
                    total_questions_analyzed=res["total_questions_analyzed"],
                    topic_stats_json=res["topic_stats"],
                    repeated_clusters_json=res["repeated_clusters"],
                    summary_notes_json=res["summary_notes"],
                    status=PyqReportStatus.PUBLISHED,
                )
                self.stdout.write(
                    self.style.SUCCESS(f"  [REPORT] Generated analysis for {board} Class {standard} {subject}")
                )
