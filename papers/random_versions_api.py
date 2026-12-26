"""
API Views for Random Versions (Mode 2: Shuffle Order & Even Random Assignment).
"""

from __future__ import annotations

from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from papers.models import DeliveryMode, Paper, PaperVersion
from papers.services.random_versions import (
    create_paraphrased_random_versions,
    create_shuffled_versions,
    execute_random_versions_delivery,
)
from schools.models import ClassSection


class PaperCreateRandomVersionsView(APIView):
    """
    POST /api/papers/{pk}/create-random-versions/
    Body: { source_version_id?, count, shuffle_options?, auto_finalize? }
    Generates `count` shuffled sets (Set A..Set N) with zero extra LLM calls.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        paper = Paper.objects.filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)
        if paper.school_id and request.user.school_id and paper.school_id != request.user.school_id:
            return Response({"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN)

        source_id = request.data.get("source_version_id")
        if source_id:
            source_ver = paper.versions.filter(pk=int(source_id)).first()
        else:
            source_ver = paper.versions.order_by("-id").first()
        if not source_ver:
            return Response({"detail": "No base version found to shuffle from."}, status=status.HTTP_400_BAD_REQUEST)

        count = max(1, min(26, int(request.data.get("count") or 1)))
        shuffle_options = bool(request.data.get("shuffle_options", True))
        auto_finalize = bool(request.data.get("auto_finalize", True))
        method = str(request.data.get("method") or "shuffle").strip().lower()
        if method not in ("shuffle", "paraphrased"):
            method = "shuffle"

        used_fallback = False
        if method == "paraphrased":
            versions, used_fallback = create_paraphrased_random_versions(
                paper=paper,
                source_version=source_ver,
                count=count,
                shuffle_options=shuffle_options,
                auto_finalize=auto_finalize,
            )
        else:
            versions = create_shuffled_versions(
                paper=paper,
                source_version=source_ver,
                count=count,
                shuffle_options=shuffle_options,
                auto_finalize=auto_finalize,
            )
        return Response(
            {
                "paper_id": paper.id,
                "method": "shuffle" if used_fallback else method,
                "paraphrase_fallback": used_fallback,
                "count": len(versions),
                "versions": [
                    {
                        "id": v.id,
                        "version_label": v.version_label,
                        "status": v.status,
                        "total_marks": float(v.total_marks or 0),
                    }
                    for v in versions
                ],
            },
            status=status.HTTP_201_CREATED,
        )


class PaperRandomVersionsDeliverView(APIView):
    """
    POST /api/papers/{pk}/deliver-random-versions/
    Body: { class_section_id?, student_ids?, version_ids?, mode?, available_from?, available_until? }
    Randomly assigns finalized untiered versions evenly across all selected students
    under one shared `batch_id`.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        paper = Paper.objects.filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)
        if not request.user.has_capability("ASSIGN_TEST"):
            return Response({"detail": "You do not have permission to assign tests."}, status=status.HTTP_403_FORBIDDEN)

        class_section = None
        cid = request.data.get("class_section_id")
        if cid:
            class_section = ClassSection.objects.filter(pk=int(cid)).first()
            if not class_section:
                return Response({"detail": "Class section not found."}, status=status.HTTP_404_NOT_FOUND)

        v_ids = request.data.get("version_ids") or []
        if v_ids:
            versions = list(paper.versions.filter(id__in=[int(i) for i in v_ids]).order_by("version_label", "id"))
        else:
            versions = list(paper.versions.filter(proficiency_tier__isnull=True, status="FINALIZED").order_by("version_label", "id"))
            if not versions:
                versions = list(paper.versions.filter(status="FINALIZED").order_by("version_label", "id"))

        mode = str(request.data.get("mode") or DeliveryMode.ONLINE).upper()
        if mode not in (DeliveryMode.ONLINE, DeliveryMode.PRINT):
            mode = DeliveryMode.ONLINE

        avail_from = parse_datetime(request.data["available_from"]) if request.data.get("available_from") else None
        avail_until = parse_datetime(request.data["available_until"]) if request.data.get("available_until") else None

        try:
            result = execute_random_versions_delivery(
                paper=paper,
                user=request.user,
                versions=versions,
                class_section=class_section,
                student_ids=request.data.get("student_ids") or [],
                mode=mode,
                available_from=avail_from,
                available_until=avail_until,
            )
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(result, status=status.HTTP_201_CREATED)
