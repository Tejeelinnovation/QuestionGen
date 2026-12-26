"""
Unified Exam / Batch Results Roster & Multi-Sheet Excel Gradebook Export.

Aggregates multiple Delivery records sharing a `batch_id` (e.g., 10 tiers x 3 sets,
or 6 random versions) into a single clean teacher-facing view with friendly track/set
labels, smart filters, pre-grouped track sections, and combined .xlsx export.
"""

from __future__ import annotations

import io
import re
from collections import defaultdict
from decimal import Decimal
from typing import Any, Dict, List, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from attempts.models import Attempt, AttemptStatus, GradingJobStatus, GradingSource
from papers.models import Delivery
from users.tiers import get_proficiency_label


def friendly_set_name(version_label: str, proficiency_tier: Optional[int], variant_index: Optional[int] = None) -> str:
    """
    Convert raw labels like 'T3-S2' or 'V2' into clean teacher-friendly set names.
    Never exposes raw 'T1'-'T10' identifiers in the UI.
    """
    raw = (version_label or "").strip()
    if proficiency_tier is not None:
        m = re.search(r"-S(\d+)$", raw, re.IGNORECASE)
        if m:
            idx = int(m.group(1))
        elif variant_index:
            idx = int(variant_index)
        else:
            idx = 1
        return f"Set {idx}"

    # Untiered random version: prefer 'Set A' .. 'Set Z'
    m_v = re.match(r"^(?:V|SET\s*)(\d+)$", raw, re.IGNORECASE)
    if m_v:
        idx = int(m_v.group(1))
        if 1 <= idx <= 26:
            return f"Set {chr(64 + idx)}"
        return f"Set {idx}"
    if len(raw) == 1 and raw.isalpha():
        return f"Set {raw.upper()}"
    return raw or "Set A"


def friendly_track_name(version_label: str, proficiency_tier: Optional[int], variant_index: Optional[int] = None) -> str:
    """Return friendly proficiency label for tiered papers, or Set label for random versions."""
    if proficiency_tier is not None:
        return get_proficiency_label(int(proficiency_tier))
    return friendly_set_name(version_label, None, variant_index)


def _student_roll_key(student: Any) -> tuple:
    roll = getattr(student, "roll_number", None)
    if roll is not None and str(roll).strip():
        digits = re.findall(r"\d+", str(roll))
        if digits:
            return (0, int(digits[0]), str(roll))
        return (1, 0, str(roll))
    full = (student.get_full_name() or student.username or "").lower()
    return (2, 0, full)


def build_batch_roster(
    deliveries: List[Delivery],
    *,
    tier_filter: Optional[int] = None,
    set_filter: str = "",
    status_filter: str = "",
    needs_review_only: bool = False,
    search: str = "",
    sort_by: str = "roll_number",
) -> Dict[str, Any]:
    """Build unified batch roster payload from a list of Delivery instances."""
    if not deliveries:
        return {}

    first = deliveries[0]
    paper = first.paper_version.paper
    batch_id = str(first.batch_id) if first.batch_id else None
    is_tiered = any(d.paper_version.proficiency_tier is not None for d in deliveries)

    all_rows: List[Dict[str, Any]] = []
    tracks_seen: Dict[str, Dict[str, Any]] = {}
    sets_seen: set[str] = set()

    # Totals across the whole batch (unfiltered KPIs)
    total_assigned = 0
    total_started = 0
    total_submitted = 0
    total_evaluated = 0
    total_not_started = 0
    total_needs_review = 0
    total_ungraded = 0
    total_failed_jobs = 0

    for d in deliveries:
        pv = d.paper_version
        tier_num = int(pv.proficiency_tier) if pv.proficiency_tier is not None else None
        var_idx = getattr(pv, "variant_index", None)
        t_label = friendly_track_name(pv.version_label, tier_num, var_idx)
        s_label = friendly_set_name(pv.version_label, tier_num, var_idx)

        track_key = f"tier_{tier_num}" if tier_num is not None else f"set_{s_label}"
        tracks_seen.setdefault(
            track_key,
            {
                "key": track_key,
                "label": t_label,
                "proficiency_tier": tier_num,
                "sort_order": tier_num if tier_num is not None else 999,
            },
        )
        sets_seen.add(s_label)

        attempts_by_student: Dict[int, Attempt] = {
            a.student_id: a for a in d.attempts.all()
        }

        assigned_students = list(d.assigned_students.all())
        for student in assigned_students:
            att = attempts_by_student.get(student.id)
            total_assigned += 1

            ungraded_cnt = 0
            needs_rev_cnt = 0
            failed_jobs_cnt = 0
            obj_marks = Decimal("0.00")
            desc_marks = Decimal("0.00")
            deductions = Decimal("0.00")

            if att is not None:
                total_started += 1
                if att.status == AttemptStatus.SUBMITTED:
                    total_submitted += 1
                elif att.status == AttemptStatus.EVALUATED:
                    total_evaluated += 1

                for ans in att.answers.all():
                    if ans.marks_awarded is None:
                        ungraded_cnt += 1
                    else:
                        qt = str((ans.question_snapshot or {}).get("question_type", "")).upper()
                        if qt in ("SHORT_ANSWER", "LONG_ANSWER", "DIAGRAM_BASED", "CASE_STUDY"):
                            desc_marks += ans.marks_awarded
                        else:
                            obj_marks += ans.marks_awarded
                    deductions += ans.negative_deduction or Decimal("0.00")
                    if ans.grading_source == GradingSource.AI_NEEDS_REVIEW:
                        needs_rev_cnt += 1

                failed_jobs_cnt = sum(
                    1 for j in att.grading_jobs.all() if j.status == GradingJobStatus.FAILED
                )
                if needs_rev_cnt > 0:
                    total_needs_review += 1
                if ungraded_cnt > 0:
                    total_ungraded += 1
                total_failed_jobs += failed_jobs_cnt
            else:
                total_not_started += 1

            full_name = (student.get_full_name() or "").strip() or student.username
            roll_no = str(getattr(student, "roll_number", "") or "").strip()
            score_val = float(att.score) if (att and att.score is not None) else None
            max_val = float(att.max_score) if att else float(pv.total_marks or 0)
            pct = round((score_val / max_val) * 100.0, 1) if (score_val is not None and max_val > 0) else None

            all_rows.append(
                {
                    "student_id": student.id,
                    "student_username": student.username,
                    "full_name": full_name,
                    "roll_number": roll_no,
                    "delivery_id": d.id,
                    "version_id": pv.id,
                    "version_label": pv.version_label,
                    "proficiency_tier": tier_num,
                    "track_key": track_key,
                    "track_label": t_label,
                    "set_label": s_label,
                    "attempt_id": att.id if att else None,
                    "status": att.status if att else "NOT_STARTED",
                    "score": score_val,
                    "max_score": max_val,
                    "percentage": pct,
                    "objective_marks": float(obj_marks),
                    "descriptive_marks": float(desc_marks),
                    "deductions": float(deductions),
                    "submitted_at": att.submitted_at if att else None,
                    "ungraded_count": ungraded_cnt,
                    "needs_review_count": needs_rev_cnt,
                    "failed_grading_jobs": failed_jobs_cnt,
                    "_sort_roll": _student_roll_key(student),
                }
            )

    # Apply filters
    filtered = all_rows
    if tier_filter is not None:
        filtered = [r for r in filtered if r["proficiency_tier"] == tier_filter]
    if set_filter:
        sf = set_filter.strip().lower()
        filtered = [r for r in filtered if r["set_label"].lower() == sf or r["track_label"].lower() == sf]
    if status_filter and status_filter.upper() != "ALL":
        st = status_filter.upper()
        if st == "NEEDS_REVIEW":
            filtered = [r for r in filtered if r["needs_review_count"] > 0 or r["failed_grading_jobs"] > 0]
        elif st == "UNGRADED":
            filtered = [r for r in filtered if r["ungraded_count"] > 0]
        else:
            filtered = [r for r in filtered if r["status"] == st]
    if needs_review_only:
        filtered = [r for r in filtered if r["needs_review_count"] > 0 or r["failed_grading_jobs"] > 0]
    if search:
        q = search.strip().lower()
        filtered = [
            r
            for r in filtered
            if q in r["full_name"].lower()
            or q in r["student_username"].lower()
            or q in r["roll_number"].lower()
            or q in r["track_label"].lower()
            or q in r["set_label"].lower()
        ]

    # Sort
    if sort_by == "name":
        filtered.sort(key=lambda r: (r["full_name"].lower(), r["student_username"].lower()))
    elif sort_by == "score":
        filtered.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0.0), r["full_name"].lower()))
    elif sort_by == "track":
        filtered.sort(key=lambda r: (r["proficiency_tier"] or 999, r["track_label"], r["set_label"], r["_sort_roll"]))
    else:
        filtered.sort(key=lambda r: r["_sort_roll"])

    # Build groups (Track / Version sections)
    grouped_map: Dict[str, Dict[str, Any]] = {}
    for r in filtered:
        t_key = r["track_key"]
        if t_key not in grouped_map:
            grouped_map[t_key] = {
                "key": t_key,
                "label": r["track_label"],
                "proficiency_tier": r["proficiency_tier"],
                "sets": set(),
                "assigned": 0,
                "submitted": 0,
                "evaluated": 0,
                "needs_review": 0,
                "ungraded": 0,
                "rows": [],
            }
        g = grouped_map[t_key]
        g["sets"].add(r["set_label"])
        g["assigned"] += 1
        if r["status"] in (AttemptStatus.SUBMITTED, AttemptStatus.EVALUATED):
            g["submitted"] += 1
        if r["status"] == AttemptStatus.EVALUATED:
            g["evaluated"] += 1
        if r["needs_review_count"] > 0 or r["failed_grading_jobs"] > 0:
            g["needs_review"] += 1
        if r["ungraded_count"] > 0:
            g["ungraded"] += 1
        g["rows"].append({k: v for k, v in r.items() if k != "_sort_roll"})

    groups = sorted(
        [
            {
                "key": g["key"],
                "label": g["label"],
                "proficiency_tier": g["proficiency_tier"],
                "sets": sorted(g["sets"]),
                "assigned": g["assigned"],
                "submitted": g["submitted"],
                "evaluated": g["evaluated"],
                "needs_review": g["needs_review"],
                "ungraded": g["ungraded"],
                "rows": g["rows"],
            }
            for g in grouped_map.values()
        ],
        key=lambda g: (g["proficiency_tier"] if g["proficiency_tier"] is not None else 999, g["label"]),
    )

    clean_rows = [{k: v for k, v in r.items() if k != "_sort_roll"} for r in filtered]
    available_tracks = sorted(
        list(tracks_seen.values()),
        key=lambda t: (t["sort_order"], t["label"]),
    )

    return {
        "batch_id": batch_id,
        "paper_id": paper.id,
        "paper_title": paper.title,
        "is_tiered": is_tiered,
        "delivery_mode": first.mode,
        "delivery_count": len(deliveries),
        "primary_delivery_id": first.id,
        "class_name": first.target_class.name if first.target_class else "",
        "total_marks": float(first.paper_version.total_marks or 0),
        "summary": {
            "total_students_assigned": total_assigned,
            "attempts_count": total_started,
            "submitted_count": total_submitted,
            "evaluated_count": total_evaluated,
            "not_started_count": total_not_started,
            "needs_review_count": total_needs_review,
            "ungraded_count": total_ungraded,
            "failed_grading_jobs_count": total_failed_jobs,
        },
        "available_tracks": available_tracks,
        "available_sets": sorted(sets_seen),
        "groups": groups,
        "rows": clean_rows,
    }


def _safe_sheet_title(raw: str, used: set[str]) -> str:
    cleaned = re.sub(r"[:\\/?*\[\]]", "_", raw or "Sheet").strip()[:31] or "Sheet"
    if cleaned not in used:
        used.add(cleaned)
        return cleaned
    for i in range(2, 100):
        suffix = f"_{i}"
        candidate = cleaned[: 31 - len(suffix)] + suffix
        if candidate not in used:
            used.add(candidate)
            return candidate
    return cleaned


def generate_batch_gradebook_xlsx(roster: Dict[str, Any]) -> bytes:
    """
    Generate combined Excel workbook:
      - Sheet 1: 'Master Summary' (all students with Track & Set columns)
      - One tab per Track / Version group
    """
    wb = Workbook()
    used_names: set[str] = set()

    header_fill = PatternFill(start_color="1B4332", end_color="1B4332", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)
    headers = [
        "Roll No.",
        "Student Name",
        "Username",
        "Track / Version",
        "Set",
        "Status",
        "Objective Marks",
        "Descriptive Marks",
        "Deductions",
        "Total Score",
        "Max Marks",
        "Percentage (%)",
        "Needs Review",
    ]

    def _populate_sheet(ws, rows: List[Dict[str, Any]]) -> None:
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
        for r in rows:
            ws.append(
                [
                    r["roll_number"] or "-",
                    r["full_name"],
                    r["student_username"],
                    r["track_label"],
                    r["set_label"],
                    r["status"],
                    r["objective_marks"],
                    r["descriptive_marks"],
                    r["deductions"],
                    r["score"] if r["score"] is not None else "",
                    r["max_score"],
                    r["percentage"] if r["percentage"] is not None else "",
                    "Yes" if (r["needs_review_count"] > 0 or r["failed_grading_jobs"] > 0) else "No",
                ]
            )
        widths = [11, 24, 18, 18, 10, 14, 14, 15, 11, 12, 11, 14, 13]
        for idx, width in enumerate(widths, start=1):
            ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = width

    ws_master = wb.active
    ws_master.title = _safe_sheet_title("Master Summary", used_names)
    _populate_sheet(ws_master, roster.get("rows", []))

    for group in roster.get("groups", []):
        ws_grp = wb.create_sheet(title=_safe_sheet_title(group["label"], used_names))
        _populate_sheet(ws_grp, group.get("rows", []))

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
