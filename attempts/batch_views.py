"""
API views for the Unified Teacher Results Hub & Grouped Exam Deliveries.
"""

from __future__ import annotations

from collections import OrderedDict
from typing import List

from django.http import HttpResponse
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from attempts.batch_roster import (
    build_batch_roster,
    friendly_set_name,
    friendly_track_name,
    generate_batch_gradebook_xlsx,
)
from attempts.models import AttemptStatus, GradingJobStatus, GradingSource
from attempts.permissions import can_teacher_access_delivery_results
from papers.models import Delivery
from papers.permissions import get_scoped_deliveries


def _fetch_batch_deliveries(batch_id) -> List[Delivery]:
    return list(
        Delivery.objects.filter(batch_id=batch_id)
        .select_related(
            "paper_version",
            "paper_version__paper",
            "paper_version__paper__school",
            "target_class",
            "created_by",
        )
        .prefetch_related(
            "assigned_students",
            "attempts",
            "attempts__student",
            "attempts__answers",
            "attempts__grading_jobs",
        )
        .order_by("paper_version__proficiency_tier", "paper_version__version_label", "id")
    )


class GroupedDeliveryListView(APIView):
    """
    GET /api/deliveries/grouped/

    Returns 1 clean exam card per `batch_id` (plus individual cards for legacy
    non-batched deliveries) with aggregate counts and Needs Review badges.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        deliveries = list(
            get_scoped_deliveries(request.user)
            .select_related("paper_version", "paper_version__paper", "target_class")
            .prefetch_related(
                "assigned_students",
                "attempts",
                "attempts__answers",
                "attempts__grading_jobs",
            )
            .order_by("-created_at", "-id")
        )

        groups: "OrderedDict[str, dict]" = OrderedDict()
        for d in deliveries:
            key = f"batch:{d.batch_id}" if d.batch_id else f"single:{d.id}"
            pv = d.paper_version
            tier_num = int(pv.proficiency_tier) if pv.proficiency_tier is not None else None
            var_idx = getattr(pv, "variant_index", None)
            t_label = friendly_track_name(pv.version_label, tier_num, var_idx)
            s_label = friendly_set_name(pv.version_label, tier_num, var_idx)

            if key not in groups:
                groups[key] = {
                    "group_key": key,
                    "batch_id": str(d.batch_id) if d.batch_id else None,
                    "primary_delivery_id": d.id,
                    "paper_id": pv.paper_id,
                    "paper_title": pv.paper.title,
                    "mode": d.mode,
                    "status": d.status,
                    "class_name": d.target_class.name if d.target_class else "",
                    "created_at": d.created_at,
                    "available_until": d.available_until,
                    "is_tiered": False,
                    "delivery_count": 0,
                    "total_marks": float(pv.total_marks or 0),
                    "total_students_assigned": 0,
                    "submitted_count": 0,
                    "evaluated_count": 0,
                    "needs_review_count": 0,
                    "failed_grading_jobs_count": 0,
                    "_tracks": set(),
                    "_sets": set(),
                }

            g = groups[key]
            g["delivery_count"] += 1
            if tier_num is not None:
                g["is_tiered"] = True
            g["_tracks"].add(t_label)
            g["_sets"].add(s_label)
            g["total_students_assigned"] += d.assigned_students.count()

            for att in d.attempts.all():
                if att.status in (AttemptStatus.SUBMITTED, AttemptStatus.EVALUATED):
                    g["submitted_count"] += 1
                if att.status == AttemptStatus.EVALUATED:
                    g["evaluated_count"] += 1
                if any(a.grading_source == GradingSource.AI_NEEDS_REVIEW for a in att.answers.all()):
                    g["needs_review_count"] += 1
                g["failed_grading_jobs_count"] += sum(
                    1 for j in att.grading_jobs.all() if j.status == GradingJobStatus.FAILED
                )

        payload = []
        for g in groups.values():
            payload.append(
                {
                    "group_key": g["group_key"],
                    "batch_id": g["batch_id"],
                    "primary_delivery_id": g["primary_delivery_id"],
                    "paper_id": g["paper_id"],
                    "paper_title": g["paper_title"],
                    "mode": g["mode"],
                    "status": g["status"],
                    "class_name": g["class_name"],
                    "created_at": g["created_at"],
                    "available_until": g["available_until"],
                    "is_tiered": g["is_tiered"],
                    "is_random_versions": (not g["is_tiered"]) and g["delivery_count"] > 1,
                    "delivery_count": g["delivery_count"],
                    "track_count": len(g["_tracks"]),
                    "set_count": len(g["_sets"]),
                    "track_labels": sorted(g["_tracks"]),
                    "total_marks": g["total_marks"],
                    "total_students_assigned": g["total_students_assigned"],
                    "submitted_count": g["submitted_count"],
                    "evaluated_count": g["evaluated_count"],
                    "needs_review_count": g["needs_review_count"],
                    "failed_grading_jobs_count": g["failed_grading_jobs_count"],
                }
            )
        return Response(payload, status=status.HTTP_200_OK)


class BatchDeliveryResultsView(APIView):
    """
    GET /api/deliveries/batch/{batch_id}/results/
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, batch_id):
        deliveries = _fetch_batch_deliveries(batch_id)
        if not deliveries:
            return Response({"detail": "Exam batch not found."}, status=status.HTTP_404_NOT_FOUND)
        if not all(can_teacher_access_delivery_results(request.user, d) for d in deliveries):
            return Response(
                {"detail": "You do not have permission to view results for this exam batch."},
                status=status.HTTP_403_FORBIDDEN,
            )

        tier_raw = request.query_params.get("tier")
        tier_filter = int(tier_raw) if (tier_raw and tier_raw.isdigit()) else None

        roster = build_batch_roster(
            deliveries,
            tier_filter=tier_filter,
            set_filter=request.query_params.get("set", ""),
            status_filter=request.query_params.get("status", ""),
            needs_review_only=request.query_params.get("needs_review") in ("1", "true", "yes"),
            search=request.query_params.get("search", ""),
            sort_by=request.query_params.get("sort", "roll_number"),
        )
        return Response(roster, status=status.HTTP_200_OK)


class BatchGradebookExportView(APIView):
    """
    GET /api/deliveries/batch/{batch_id}/export-gradebook/
    Exports combined Master Summary + one tab per Track / Version.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, batch_id):
        deliveries = _fetch_batch_deliveries(batch_id)
        if not deliveries:
            return Response({"detail": "Exam batch not found."}, status=status.HTTP_404_NOT_FOUND)
        if not all(can_teacher_access_delivery_results(request.user, d) for d in deliveries):
            return Response(
                {"detail": "You do not have permission to export this exam gradebook."},
                status=status.HTTP_403_FORBIDDEN,
            )

        roster = build_batch_roster(deliveries, sort_by=request.query_params.get("sort", "roll_number"))
        xlsx_bytes = generate_batch_gradebook_xlsx(roster)

        safe_title = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in roster["paper_title"]).strip("_") or "Exam"
        filename = f"Gradebook_{safe_title}_Combined.xlsx"
        response = HttpResponse(
            xlsx_bytes,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response["Access-Control-Expose-Headers"] = "Content-Disposition"
        return response
