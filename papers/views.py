"""
Views for the papers app.

Teacher Question Workflow Endpoints:
1.  POST /api/papers/                                      -> PaperListCreateView (create paper shell)
2.  POST /api/papers/{id}/select-questions/                -> PaperSelectQuestionsView (review candidate questions)
3.  POST /api/papers/{id}/versions/                        -> PaperVersionListCreateView (create immutable version)
4.  POST /api/papers/{id}/versions/{version_id}/clone/     -> PaperVersionCloneView (clone to new version)
5.  GET  /api/papers/                                      -> PaperListCreateView (scoped list)
6.  GET  /api/papers/{id}/                                 -> PaperDetailView (paper detail)
7.  GET  /api/papers/{id}/versions/                        -> PaperVersionListCreateView (list versions)
8.  GET  /api/papers/{id}/versions/{version_id}/           -> PaperVersionDetailView (version detail + snapshot)
9.  POST /api/papers/{id}/versions/{version_id}/finalize/  -> PaperVersionFinalizeView (explicit finalize step)
10. POST /api/papers/{id}/versions/{version_id}/deliver/   -> PaperVersionDeliverView (create delivery record)
11. GET  /api/papers/{id}/versions/{version_id}/print/     -> PaperVersionPrintView (structured print output)
12. GET  /api/deliveries/                                  -> DeliveryListView (scoped list)
13. GET  /api/deliveries/{id}/                             -> DeliveryDetailView (delivery detail)
"""

from __future__ import annotations

from typing import Any, List, Optional, Tuple

import logging
import os
import re
import threading
from django.conf import settings
from django.db import models, transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)

from content.filters import filter_questions
from content.models import Question
from core.audit import log_action
from core.models import NotificationCategory
from core.notifications import notify_users
from users.models import User
from .models import (
    Delivery,
    DeliveryMode,
    DeliveryStatus,
    GenerationJobStatus,
    Paper,
    PaperExportJob,
    PaperStatus,
    PaperVersion,
    VersionStatus,
    get_next_version_label,
)
from .selection import select_questions_for_quota, select_questions_for_specification
from .permissions import (
    CanAssignTest,
    CanCreatePaper,
    get_scoped_deliveries,
    get_scoped_papers,
)
from .serializers import (
    CloneVersionSerializer,
    CreateVersionSerializer,
    DeliveryCreateSerializer,
    DeliverySerializer,
    FinalizeAllVersionsSerializer,
    PaperCreateSerializer,
    PaperDetailSerializer,
    PaperListSerializer,
    PaperPrintSerializer,
    PaperVersionDetailSerializer,
    PaperVersionListSerializer,
    QuestionPreviewSerializer,
    SelectQuestionsRequestSerializer,
    TieredDeliveryCreateSerializer,
    TieredGenerateRequestSerializer,
)


def _build_question_snapshot(questions: list[Question]) -> list[dict[str, Any]]:
    """Build the immutable question snapshot dictionary list with source fidelity."""
    snapshot = []
    for q in questions:
        subj = ""
        chap = ""
        top = ""
        if hasattr(q, "topic") and q.topic:
            top = q.topic.name
            if hasattr(q.topic, "chapter") and q.topic.chapter:
                chap = q.topic.chapter.title
                if hasattr(q.topic.chapter, "book") and q.topic.chapter.book:
                    subj = q.topic.chapter.book.subject
        snapshot.append({
            "question_id": q.id,
            "question_text": q.question_text,
            "question_type": q.question_type,
            "marks": float(q.marks),
            "difficulty": q.difficulty,
            "learner_level": q.learner_level,
            "options": q.options,
            "correct_answer": q.correct_answer,
            "explanation": getattr(q, "explanation", "") or "",
            "bank_source": getattr(q, "bank_source", "GLOBAL"),
            "variant_id": getattr(q, "selected_variant_id", None),
            "subject": subj,
            "chapter_title": chap,
            "topic_name": top,
            "source_reference": q.source_reference,
            "diagram": getattr(q, "diagram", None) or (getattr(q, "metadata", {}).get("diagram") if hasattr(q, "metadata") and isinstance(q.metadata, dict) else None),
        })
    return snapshot


# ---------------------------------------------------------------------------
# 1. Paper List & Create View
# ---------------------------------------------------------------------------

class PaperListCreateView(APIView):
    """
    GET  /api/papers/  -> Scoped list of papers
    POST /api/papers/  -> Create a new Paper shell
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        papers = get_scoped_papers(request.user).annotate(
            version_count_annotated=models.Count("versions", distinct=True),
            delivery_count_annotated=models.Count("versions__deliveries", distinct=True),
        )
        serializer = PaperListSerializer(papers, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        if not request.user.has_capability("CREATE_PAPER"):
            return Response(
                {"detail": "You do not have the 'CREATE_PAPER' capability required for this action."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = PaperCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            paper = serializer.save(
                created_by=request.user,
                school=request.user.school,
            )

            # Fast Multimodal PDF Processing: Attach proxy URLs immediately (<5ms)
            # and archive to Google Drive asynchronously in a background thread.
            if paper.specifications and paper.specifications.get("source_mode") == "pdf":
                try:
                    from papers.services.pdf_harvester import PdfInspectionService
                    insp_id = paper.specifications.get("inspection_id")
                    selected_fig_ids = paper.specifications.get("selected_figure_ids", [])
                    cached_insp = PdfInspectionService.get_inspection_data(insp_id)
                    if cached_insp:
                        det_subject = cached_insp.get("detected_subject")
                        det_title = cached_insp.get("detected_title")
                        raw_fn = cached_insp.get("filename", "")
                        clean_fn = os.path.splitext(raw_fn)[0].replace("_", " ").strip()

                        # Auto-populate subject if blank or corrupted with page markers
                        has_bad_subject = not paper.subjects or any("page" in str(s).lower() or "---" in str(s) for s in paper.subjects)
                        if has_bad_subject and det_subject:
                            paper.subjects = [det_subject]
                            paper.save(update_fields=["subjects"])

                        # Auto-replace raw filename or page-marker corrupted title with clean title (e.g. "Chemistry Exam Paper")
                        curr_title_clean = paper.title.strip().lower()
                        is_raw_or_corrupted = (
                            not curr_title_clean or
                            curr_title_clean in [clean_fn.lower(), f"{clean_fn.lower()} examination", f"{clean_fn.lower()} exam", f"{clean_fn.lower()} exam paper"] or
                            bool(re.match(r"^[a-z]{2,5}\d{1,5}(\s+(examination|exam|exam paper))?$", curr_title_clean)) or
                            "---" in curr_title_clean or
                            "page" in curr_title_clean
                        )
                        if is_raw_or_corrupted and det_title and not (paper.specifications or {}).get("title_modified"):
                            paper.title = det_title
                            paper.save(update_fields=["title"])

                        detected_map = {f["figure_id"]: f for f in cached_insp.get("detected_figures", [])}
                        disk_dir = os.path.join(settings.MEDIA_ROOT, "diagrams")
                        os.makedirs(disk_dir, exist_ok=True)

                        initial_diagrams = []
                        figs_needing_drive_upload = []
                        for fig_id in selected_fig_ids:
                            fig_meta = detected_map.get(fig_id, {})
                            existing_drive_id = str(fig_meta.get("drive_file_id") or "")
                            existing_web_link = str(fig_meta.get("web_view_link") or "")
                            if not existing_drive_id and not existing_web_link:
                                figs_needing_drive_upload.append(fig_id)
                                target_file = os.path.join(disk_dir, f"{fig_id}.png")
                                if not os.path.exists(target_file):
                                    raw_b = PdfInspectionService.get_figure_bytes(fig_id, insp_id)
                                    if raw_b:
                                        try:
                                            with open(target_file, "wb") as df:
                                                df.write(raw_b)
                                        except Exception as d_err:
                                            logger.warning(f"Failed to cache diagram {fig_id} on disk: {d_err}")
                                        del raw_b

                            clean_fig_title = (
                                PdfInspectionService.clean_academic_caption(fig_meta.get("caption", ""))
                                or f"Figure (Page {fig_meta.get('page_number', 1)})"
                            )
                            initial_diagrams.append({
                                "figure_id": fig_id,
                                "title": clean_fig_title,
                                "page_number": fig_meta.get("page_number", 1),
                                "thumbnail_b64": fig_meta.get("thumbnail_b64", ""),
                                "image_url": fig_meta.get("image_url") or f"/api/papers/diagram-asset/{fig_id}/",
                                "drive_file_id": existing_drive_id,
                                "web_view_link": existing_web_link,
                            })

                        paper.specifications["attached_diagrams"] = initial_diagrams
                        paper.specifications["extracted_text"] = cached_insp.get("full_text", "")
                        paper.specifications["pdf_filename"] = cached_insp.get("filename", "")
                        paper.specifications["word_count"] = cached_insp.get("word_count", 0)
                        if cached_insp.get("canonical_pdf_id"):
                            paper.specifications["canonical_pdf_id"] = cached_insp.get("canonical_pdf_id")
                        if cached_insp.get("file_sha256"):
                            paper.specifications["file_sha256"] = cached_insp.get("file_sha256")
                        paper.save(update_fields=["specifications"])

                        all_fig_ids_needing_drive_upload = [
                            f["figure_id"]
                            for f in cached_insp.get("detected_figures", [])
                            if isinstance(f, dict)
                            and f.get("figure_id")
                            and not (f.get("drive_file_id") or f.get("web_view_link"))
                        ]
                        figs_to_upload_total = list(dict.fromkeys([*figs_needing_drive_upload, *all_fig_ids_needing_drive_upload]))
                        selected_set = set(selected_fig_ids)

                        from content_ingestion.storage.drive_client import GoogleDriveClient

                        # Asynchronous non-blocking Google Drive archival:
                        # Archive ALL detected diagrams to Google Drive + CanonicalPdfDocument so future
                        # teachers see every diagram, while attaching ONLY `selected_fig_ids` to this paper.
                        if figs_to_upload_total and GoogleDriveClient().is_configured:
                            canonical_id_for_bg = cached_insp.get("canonical_pdf_id")

                            def _bg_drive_upload(p_id, i_id, f_ids, s_set, p_title, c_id=None):
                                try:
                                    uploaded = PdfInspectionService.upload_selected_figures_to_drive(
                                        inspection_id=i_id,
                                        selected_figure_ids=f_ids,
                                        paper_title=p_title,
                                    )
                                    uploaded_by_id = {u["figure_id"]: u for u in uploaded if u.get("figure_id")}
                                    from papers.models import Paper
                                    p = Paper.objects.filter(id=p_id).first()
                                    if p and p.specifications and uploaded_by_id:
                                        existing_diags = list(p.specifications.get("attached_diagrams") or [])
                                        merged_diags = [
                                            uploaded_by_id.get(d.get("figure_id"), d)
                                            for d in existing_diags
                                            if d.get("figure_id") in s_set
                                        ]
                                        p.specifications["attached_diagrams"] = merged_diags
                                        p.save(update_fields=["specifications"])
                                    if c_id and uploaded:
                                        try:
                                            from content_ingestion.canonical_service import update_canonical_diagrams_from_paper
                                            update_canonical_diagrams_from_paper(c_id, uploaded)
                                        except Exception as c_err:
                                            logger.warning(f"Canonical diagram update error: {c_err}")
                                except Exception as bg_err:
                                    logger.warning(f"Background Google Drive upload error: {bg_err}")

                            transaction.on_commit(
                                lambda p_id=paper.id, i_id=insp_id, f_ids=figs_to_upload_total, s_set=selected_set, p_title=paper.title, c_id=canonical_id_for_bg: (
                                    threading.Thread(
                                        target=_bg_drive_upload,
                                        args=(p_id, i_id, f_ids, s_set, p_title, c_id),
                                        daemon=True,
                                    ).start()
                                )
                            )

                except Exception as pdf_err:
                    logger.warning(f"Failed to process PDF attachments for paper #{paper.id}: {pdf_err}")

            log_action(
                user=request.user,
                action="paper.created",
                target=paper,
                metadata={
                    "title": paper.title,
                    "chapter_id": paper.chapter_id,
                    "subjects": paper.subjects,
                    "duration_minutes": paper.duration_minutes,
                    "total_question_count": paper.total_question_count,
                    "school_id": paper.school_id,
                },
            )

        return Response(
            PaperDetailSerializer(paper).data,
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------------------------
# Paper Detail View
# ---------------------------------------------------------------------------

class PaperDetailView(APIView):
    """
    GET /api/papers/{id}/ -> Paper detail with versions list
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)
        serializer = PaperDetailSerializer(paper)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def patch(self, request, pk):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)
        if not request.user.has_capability("CREATE_PAPER"):
            return Response(
                {"detail": "You do not have permission to modify papers."},
                status=status.HTTP_403_FORBIDDEN,
            )
        for field in ["title", "instructions", "duration_minutes", "total_question_count", "specifications", "subjects"]:
            if field in request.data:
                setattr(paper, field, request.data[field])

        # If subjects were updated and paper has specifications, keep specifications in sync
        if "subjects" in request.data and isinstance(paper.specifications, dict):
            specs = dict(paper.specifications)
            if paper.subjects and len(paper.subjects) > 0:
                specs["detected_subject"] = paper.subjects[0]
            specs["subject_modified_by_user"] = True
            paper.specifications = specs

        paper.save()
        return Response(PaperDetailSerializer(paper).data, status=status.HTTP_200_OK)

    def delete(self, request, pk):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        if not request.user.has_capability("CREATE_PAPER") and paper.created_by != request.user and not request.user.is_superuser:
            return Response(
                {"detail": "You do not have permission to delete this paper."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Validation: check if this paper has been assigned/delivered to any class or student
        delivery_qs = Delivery.objects.filter(paper_version__paper=paper)
        delivery_count = delivery_qs.count()
        if delivery_count > 0:
            return Response(
                {
                    "detail": (
                        f"Cannot delete paper: It has already been assigned or delivered "
                        f"({delivery_count} test delivery session(s) exist). "
                        "To protect student records and academic integrity, assigned papers cannot be deleted."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            log_action(
                user=request.user,
                action="paper.deleted",
                target=paper,
                metadata={
                    "paper_id": paper.id,
                    "title": paper.title,
                    "school_id": paper.school_id,
                },
            )
            paper.delete()

        return Response(
            {"detail": f"Paper '{paper.title}' (Paper #{paper.id}) was deleted successfully."},
            status=status.HTTP_200_OK,
        )



# ---------------------------------------------------------------------------
# 2. Select Questions (Review Candidate Questions)
# ---------------------------------------------------------------------------

class PaperSelectQuestionsView(APIView):
    """
    POST /api/papers/{id}/select-questions/

    Runs content.filters.filter_questions() to return candidate questions
    for the paper's chapter, allowing teacher review before version creation.
    Does NOT persist any record.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        if not request.user.has_capability("CREATE_PAPER") and not request.user.has_capability(
            "GENERATE_SELECT_QUESTIONS"
        ):
            return Response(
                {"detail": "You do not have permission to select questions for papers."},
                status=status.HTTP_403_FORBIDDEN,
            )

        req_serializer = SelectQuestionsRequestSerializer(data=request.data)
        req_serializer.is_valid(raise_exception=True)
        data = req_serializer.validated_data
        _persist_paper_output_language(paper, data.get("output_language"))

        # Multimodal Fast Path for Teacher-Uploaded PDF
        if paper.specifications and paper.specifications.get("source_mode") == "pdf":
            from generation.services.llm_generation import LLMQuestionGenerationService
            llm_service = LLMQuestionGenerationService()
            target_quantity = (
                data.get("total_question_count")
                or data.get("quantity")
                or paper.total_question_count
                or 5
            )
            mark_dist = data.get("mark_distribution") or []
            if mark_dist:
                target_quantity = sum(int(t.get("count", 0)) for t in mark_dist)

            extracted_text = paper.specifications.get("extracted_text", "")
            insp_id = paper.specifications.get("inspection_id")
            if not extracted_text and insp_id:
                try:
                    from papers.services.pdf_harvester import PdfInspectionService
                    cached_insp = PdfInspectionService.get_inspection_data(insp_id)
                    if cached_insp:
                        extracted_text = cached_insp.get("full_text", "")
                        paper.specifications["extracted_text"] = extracted_text
                        if not paper.specifications.get("pdf_filename"):
                            paper.specifications["pdf_filename"] = cached_insp.get("filename", "")
                        paper.save(update_fields=["specifications"])
                except Exception as rec_err:
                    logger.debug(f"Could not recover cached inspection text: {rec_err}")

            llm_constraints = {
                "source_text": extracted_text,
                "inspection_id": insp_id,
                "attached_figures": paper.specifications.get("attached_diagrams", []),
                "output_language": (
                    data.get("output_language")
                    or paper.specifications.get("output_language")
                    or "en"
                ),
                "difficulty": data.get("difficulty", "MEDIUM"),
                "question_type": data.get("question_type", "ANY"),
                "learner_level": data.get("learner_level", "INTERMEDIATE"),
                "marks_per_question": data.get("marks_per_question", 2.0),
                "quantity": target_quantity,
                "total_marks": data.get("total_marks"),
                "mark_distribution": mark_dist,
                "difficulty_distribution": data.get("difficulty_distribution", {}),
            }
            from content_ingestion.question_pool_service import (
                resolve_canonical_pdf_for_paper,
                resolve_questions_with_pool,
            )
            from papers.services.async_generator import format_drafts_for_review

            canon_doc = resolve_canonical_pdf_for_paper(paper)

            def _run_llm_sync(req_constraints):
                drafts = llm_service.generate_questions(
                    chapter=paper.chapter,
                    constraints=req_constraints,
                )
                return format_drafts_for_review(drafts, paper)

            formatted_questions, _pool_stats = resolve_questions_with_pool(
                canonical_pdf=canon_doc,
                constraints=llm_constraints,
                llm_generator_fn=_run_llm_sync,
                default_qty=int(target_quantity),
                paper=paper,
            )

            return Response(
                {
                    "paper_id": paper.id,
                    "chapter_id": paper.chapter_id,
                    "subjects": paper.subjects,
                    "duration_minutes": paper.duration_minutes,
                    "total_question_count": len(formatted_questions),
                    "count": len(formatted_questions),
                    "questions": formatted_questions,
                },
                status=status.HTTP_200_OK,
            )

        # Multi-source candidate pooling:
        # Include Global QBM questions + own school's private questions.
        # Strictly exclude other organizations' question banks.
        target_school = paper.school or getattr(request.user, "school", None)
        target_school_id = target_school.id if target_school else None
        scope_filter = Q(bank_source="GLOBAL")
        if target_school_id:
            scope_filter |= Q(school_id=target_school_id)

        qs = Question.objects.select_related(
            "topic", "topic__chapter", "topic__chapter__book"
        ).prefetch_related("variants", "topics").filter(
            scope_filter,
            is_active=True,
        )

        # Gate 2 — Validation (Task 8 PDF Section 13 & 14):
        # Where the school's validation workflow is enabled, candidate pool must be strictly APPROVED.
        if target_school and getattr(target_school, "validation_workflow_enabled", False):
            qs = qs.filter(validation_status="APPROVED")


        # Syllabus scoping
        chapter_ids = data.get("chapter_ids")
        if chapter_ids:
            qs = qs.filter(topic__chapter_id__in=chapter_ids)
        elif paper.chapter_id:
            qs = qs.filter(topic__chapter=paper.chapter)

        subjects_filter = data.get("subjects") or paper.subjects
        if subjects_filter:
            qs = qs.filter(topic__chapter__book__subject__in=subjects_filter)

        topic_ids = data.get("topic_ids")
        if topic_ids:
            qs = qs.filter(topic_id__in=topic_ids)

        # Standard filters
        filter_params = {}
        if data.get("difficulty"):
            filter_params["difficulty"] = data["difficulty"]
        if data.get("question_type"):
            filter_params["question_type"] = data["question_type"]
        if data.get("learner_level"):
            filter_params["learner_level"] = data["learner_level"]
        if data.get("marks_per_question") is not None:
            filter_params["marks"] = data["marks_per_question"]

        qs = filter_questions(qs, filter_params)
        qs = qs.order_by("topic_id", "difficulty", "id")

        pool = list(qs)
        spec = dict(data)
        if paper.specifications:
            for k, v in paper.specifications.items():
                if k not in spec or spec[k] is None:
                    spec[k] = v
        if paper.total_question_count and not spec.get("total_question_count") and not spec.get("quantity"):
            spec["total_question_count"] = paper.total_question_count

        selected_questions, error_msg = select_questions_for_specification(pool, spec)
        if error_msg:
            return Response(
                {"detail": error_msg, "total_marks": [error_msg]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = QuestionPreviewSerializer(selected_questions, many=True)

        return Response(
            {
                "paper_id": paper.id,
                "chapter_id": paper.chapter_id,
                "subjects": paper.subjects,
                "duration_minutes": paper.duration_minutes,
                "total_question_count": paper.total_question_count,
                "count": len(serializer.data),
                "questions": serializer.data,
            },
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# 3. Paper Version List & Create View
# ---------------------------------------------------------------------------

class PaperVersionListCreateView(APIView):
    """
    GET  /api/papers/{id}/versions/ -> List all versions of a paper
    POST /api/papers/{id}/versions/ -> Create an immutable PaperVersion with snapshot
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        versions = paper.versions.all()
        serializer = PaperVersionListSerializer(versions, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request, pk):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        if not request.user.has_capability("CREATE_PAPER"):
            return Response(
                {"detail": "You do not have the 'CREATE_PAPER' capability required for this action."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = CreateVersionSerializer(data=request.data, context={"request": request, "paper": paper})
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data

        if "snapshot_data" in validated:
            snapshot = validated["snapshot_data"]
        else:
            resolved_questions = validated["resolved_questions"]
            snapshot = _build_question_snapshot(resolved_questions)

        # Determine version label
        proficiency_tier = validated.get("proficiency_tier")
        variant_index = validated.get("variant_index") or 1
        version_label = validated.get("version_label") or get_next_version_label(
            paper,
            proficiency_tier=proficiency_tier,
            variant_index=variant_index,
        )

        with transaction.atomic():
            version = PaperVersion(
                paper=paper,
                version_label=version_label,
                proficiency_tier=proficiency_tier,
                variant_index=variant_index,
                question_snapshot=snapshot,
                constraints_used=validated.get("constraints_used", {}),
                status=validated.get("status", VersionStatus.DRAFT),
            )
            version.save()

            # Enrich global PDF question pool silently when a PDF paper version is saved
            try:
                from content_ingestion.question_pool_service import (
                    resolve_canonical_pdf_for_paper,
                    store_master_questions_to_pool,
                    store_variant_bundles_to_pool,
                )

                canon_doc = resolve_canonical_pdf_for_paper(paper)
                if canon_doc and snapshot:
                    if int(version.variant_index or 1) <= 1:
                        store_master_questions_to_pool(canonical_pdf=canon_doc, questions=snapshot)
                    else:
                        store_variant_bundles_to_pool(
                            canonical_pdf=canon_doc,
                            bundles=[
                                {"variant_index": int(version.variant_index), "questions": snapshot}
                            ],
                        )
            except Exception as pool_err:
                logger.debug(f"Could not sync PaperVersion #{version.pk} to question pool: {pool_err}")

            log_action(
                user=request.user,
                action="version.created",
                target=version,
                metadata={
                    "paper_id": paper.id,
                    "version_label": version.version_label,
                    "total_marks": version.total_marks,
                    "question_count": len(snapshot),
                },
            )

        return Response(
            PaperVersionDetailSerializer(version).data,
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------------------------
# 7. Paper Version Detail View
# ---------------------------------------------------------------------------

class PaperVersionDetailView(APIView):
    """
    GET /api/papers/{id}/versions/{version_id}/ -> Full version detail including snapshot
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, pk, version_pk):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        version = paper.versions.filter(pk=version_pk).first()
        if not version:
            return Response({"detail": "Paper version not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = PaperVersionDetailSerializer(version)
        return Response(serializer.data, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# 8. Explicit Finalize Step View
# ---------------------------------------------------------------------------

class PaperVersionFinalizeView(APIView):
    """
    POST /api/papers/{id}/versions/{version_id}/finalize/

    Explicitly marks a PaperVersion as FINALIZED, locking its snapshot
    and allowing delivery.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk, version_pk):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        if not request.user.has_capability("CREATE_PAPER"):
            return Response(
                {"detail": "You do not have permission to finalize paper versions."},
                status=status.HTTP_403_FORBIDDEN,
            )

        version = paper.versions.filter(pk=version_pk).first()
        if not version:
            return Response({"detail": "Paper version not found."}, status=status.HTTP_404_NOT_FOUND)

        with transaction.atomic():
            version.status = VersionStatus.FINALIZED
            version.save()

            if paper.status == PaperStatus.DRAFT:
                paper.status = PaperStatus.FINALIZED
                paper.save()

            log_action(
                user=request.user,
                action="version.finalized",
                target=version,
                metadata={"version_id": version.id, "version_label": version.version_label},
            )

        return Response(
            PaperVersionDetailSerializer(version).data,
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# 4. Clone Paper Version View
# ---------------------------------------------------------------------------

class PaperVersionCloneView(APIView):
    """
    POST /api/papers/{id}/versions/{version_id}/clone/

    Creates a new version (e.g. Version B/C) without mutating the source version.
    Accepts an explicit list of question_ids or reselects from the source
    version's constraints_used pool.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk, version_pk):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        if not request.user.has_capability("CREATE_PAPER"):
            return Response(
                {"detail": "You do not have the 'CREATE_PAPER' capability required for this action."},
                status=status.HTTP_403_FORBIDDEN,
            )

        source_version = paper.versions.filter(pk=version_pk).first()
        if not source_version:
            return Response(
                {"detail": "Source paper version not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        clone_serializer = CloneVersionSerializer(data=request.data)
        clone_serializer.is_valid(raise_exception=True)
        data = clone_serializer.validated_data

        target_status = data.get("status", VersionStatus.DRAFT)
        explicit_qids = data.get("question_ids")

        if explicit_qids:
            questions_by_id = {
                q.id: q
                for q in Question.objects.select_related(
                    "topic", "topic__chapter", "topic__chapter__book"
                ).filter(id__in=explicit_qids, is_active=True)
            }
            missing = [qid for qid in explicit_qids if qid not in questions_by_id]
            if missing:
                return Response(
                    {"question_ids": f"Questions with IDs {missing} do not exist or are inactive."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if paper.school and getattr(paper.school, "validation_workflow_enabled", False):
                unapproved = [qid for qid in explicit_qids if questions_by_id[qid].validation_status != "APPROVED"]
                if unapproved:
                    return Response(
                        {"question_ids": f"Questions with IDs {unapproved} cannot be used because they are not yet Approved."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            resolved_questions = [questions_by_id[qid] for qid in explicit_qids]
            constraints_used = source_version.constraints_used.copy()
        else:
            # Reselect from the source version's constraints_used
            constraints_used = source_version.constraints_used.copy()
            source_qids = {item["question_id"] for item in source_version.question_snapshot}

            candidate_qs = Question.objects.select_related(
                "topic", "topic__chapter", "topic__chapter__book"
            ).filter(
                topic__chapter=paper.chapter,
                is_active=True,
            )

            if paper.school and getattr(paper.school, "validation_workflow_enabled", False):
                candidate_qs = candidate_qs.filter(validation_status="APPROVED")

            topic_ids = constraints_used.get("topic_ids")
            if topic_ids:
                candidate_qs = candidate_qs.filter(topic_id__in=topic_ids)

            filter_params = {}
            for k in ["difficulty", "question_type", "learner_level"]:
                if constraints_used.get(k):
                    filter_params[k] = constraints_used[k]
            if constraints_used.get("marks_per_question") is not None:
                filter_params["marks"] = constraints_used["marks_per_question"]

            candidate_qs = filter_questions(candidate_qs, filter_params)

            # Prioritize questions not in source version to produce a real alternate version
            fresh_candidates = [q for q in candidate_qs if q.id not in source_qids]
            quantity = constraints_used.get("quantity") or len(source_version.question_snapshot)

            if len(fresh_candidates) >= quantity:
                resolved_questions = fresh_candidates[:quantity]
            else:
                # Include existing candidates if not enough fresh ones
                combined = fresh_candidates + [q for q in candidate_qs if q.id in source_qids]
                resolved_questions = combined[:quantity]

            if not resolved_questions:
                return Response(
                    {"detail": "No eligible questions found to clone this version."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        snapshot = _build_question_snapshot(resolved_questions)
        next_label = get_next_version_label(paper)

        with transaction.atomic():
            new_version = PaperVersion(
                paper=paper,
                version_label=next_label,
                question_snapshot=snapshot,
                constraints_used=constraints_used,
                status=target_status,
            )
            new_version.save()

            log_action(
                user=request.user,
                action="version.cloned",
                target=new_version,
                metadata={
                    "source_version_id": source_version.id,
                    "source_version_label": source_version.version_label,
                    "new_version_id": new_version.id,
                    "new_version_label": new_version.version_label,
                    "paper_id": paper.id,
                },
            )

        return Response(
            PaperVersionDetailSerializer(new_version).data,
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------------------------
# 8. Deliver Paper Version View
# ---------------------------------------------------------------------------

class PaperVersionDeliverView(APIView):
    """
    POST /api/papers/{id}/versions/{version_id}/deliver/

    Creates a Delivery record (PRINT or ONLINE).
    Validation:
    - Version must be in FINALIZED status.
    - If ONLINE mode, student_ids must have at least one student.
    - Assigned students must be within teacher's scope (created_by=request.user).
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk, version_pk):
        if not request.user.has_capability("ASSIGN_TEST"):
            return Response(
                {"detail": "You do not have the 'ASSIGN_TEST' capability required for this action."},
                status=status.HTTP_403_FORBIDDEN,
            )

        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        version = paper.versions.filter(pk=version_pk).first()
        if not version:
            return Response({"detail": "Paper version not found."}, status=status.HTTP_404_NOT_FOUND)

        # Enforce finalized check
        if version.status == VersionStatus.DRAFT:
            return Response(
                {"detail": "Cannot deliver a PaperVersion with DRAFT status. Please finalize the version first."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = DeliveryCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        mode = data["mode"]
        student_ids = data.get("student_ids", [])

        # Validate student scope
        assigned_students = []
        if mode == DeliveryMode.ONLINE:
            # Query candidate students
            students_qs = User.objects.filter(id__in=student_ids)

            # Scope enforcement:
            # Super Admin: any student
            # School Admin: within own school
            # Teacher: only students created_by request.user
            if request.user.school_id is not None:
                if request.user.has_capability("VIEW_SCHOOL_WIDE_CONTROLS"):
                    valid_students = students_qs.filter(school=request.user.school)
                else:
                    target_class = data.get("target_class")
                    from schools.models import ClassSection, ClassSubjectTeacher  # noqa: PLC0415

                    teacher_classes = ClassSection.objects.filter(
                        Q(class_teacher=request.user) | Q(subject_teachers__teacher=request.user)
                    )
                    valid_scope = Q(created_by=request.user) | Q(class_section__in=teacher_classes)
                    if target_class and target_class.school_id == request.user.school_id:
                        valid_scope |= Q(class_section=target_class)
                    valid_students = students_qs.filter(school=request.user.school).filter(valid_scope)

                valid_ids = set(valid_students.values_list("id", flat=True))
                out_of_scope_ids = [sid for sid in student_ids if sid not in valid_ids]
                if out_of_scope_ids:
                    return Response(
                        {
                            "detail": (
                                f"Cannot assign test to students outside your scope: {out_of_scope_ids}."
                            )
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                assigned_students = list(valid_students)
            else:
                assigned_students = list(students_qs)

            # Enforce strict Tier Lock when delivering a tier-calibrated PaperVersion online
            if version.proficiency_tier is not None:
                from users.tiers import get_proficiency_label

                version_tier = int(version.proficiency_tier)
                mismatched_students = [
                    s
                    for s in assigned_students
                    if int(getattr(s, "proficiency_tier", 1) or 1) != version_tier
                ]
                if mismatched_students:
                    tier_label = get_proficiency_label(version_tier)
                    return Response(
                        {
                            "detail": (
                                f"Tier mismatch blocked: this version is calibrated strictly for "
                                f"#{version_tier} {tier_label}. {len(mismatched_students)} selected student(s) "
                                f"belong to another tier. Use Smart Tiered Delivery to assign everyone their matching tier set."
                            )
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

        with transaction.atomic():
            delivery = Delivery.objects.create(
                paper_version=version,
                mode=mode,
                status=data.get("status", DeliveryStatus.ACTIVE),
                target_class=data.get("target_class"),
                available_from=data.get("available_from"),
                available_until=data.get("available_until"),
                created_by=request.user,
            )
            if assigned_students:
                delivery.assigned_students.set(assigned_students)

            log_action(
                user=request.user,
                action="delivery.created",
                target=delivery,
                metadata={
                    "delivery_id": delivery.id,
                    "paper_version_id": version.id,
                    "mode": delivery.mode,
                    "target_class_id": delivery.target_class_id,
                    "assigned_students_count": len(assigned_students),
                },
            )
            if delivery.mode == DeliveryMode.ONLINE and assigned_students:
                p_title = getattr(version.paper, "title", "New Exam")
                notify_users(
                    assigned_students,
                    title=f"New Test Assigned: {p_title}",
                    message=f"You have a new online test ({float(version.total_marks)} marks). Open Tests to begin.",
                    category=NotificationCategory.EXAM,
                    event_type="delivery.assigned",
                    action_url=f"/deliveries/{delivery.id}/attempt",
                    target_type="delivery",
                    target_id=delivery.id,
                )

        return Response(
            DeliverySerializer(delivery, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------------------------
# 9. Print Representation View
# ---------------------------------------------------------------------------

class PaperVersionPrintView(APIView):
    """
    GET /api/papers/{id}/versions/{version_id}/print/

    Returns structured representation suitable for print/PDF rendering.
    Uses the exact same underlying question_snapshot.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, pk, version_pk):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        version = paper.versions.filter(pk=version_pk).first()
        if not version:
            return Response({"detail": "Paper version not found."}, status=status.HTTP_404_NOT_FOUND)

        # Format questions for print
        formatted_questions = []
        for idx, q_data in enumerate(version.question_snapshot, start=1):
            fq = {
                "question_number": idx,
                "question_id": q_data.get("question_id"),
                "question_text": q_data.get("question_text"),
                "question_type": q_data.get("question_type"),
                "marks": q_data.get("marks"),
                "options": q_data.get("options"),
                "diagram": q_data.get("diagram"),
            }
            if q_data.get("question_text_en"):
                fq["question_text_en"] = q_data.get("question_text_en")
            if q_data.get("options_en"):
                fq["options_en"] = q_data.get("options_en")
            if q_data.get("language_meta"):
                fq["language_meta"] = q_data.get("language_meta")
            formatted_questions.append(fq)

        school_name = ""
        if paper.school:
            school_name = paper.school.name
        elif getattr(request.user, "school", None) and request.user.school:
            school_name = request.user.school.name

        paper_subjects = list(paper.subjects or [])
        det_sub = (paper.specifications or {}).get("detected_subject") if paper.specifications else None
        
        # Strip out page markers, raw file codes, or .pdf extensions from printed subjects
        clean_subjects = [
            str(s).strip() for s in paper_subjects
            if s and not any(bad in str(s).lower() for bad in ["page", "---", ".pdf"])
            and not re.match(r"^[a-z]{2,5}\d{1,5}$", str(s).strip(), re.I)
        ]
        if not clean_subjects and det_sub:
            clean_subjects = [det_sub]

        # Clean print title if it contains legacy page markers like "Chemistry: --- [Page 1] ---"
        clean_title = paper.title or ""
        if "---" in clean_title or re.search(r"\[page\s*\d+\]", clean_title, re.I):
            sub_name = det_sub or (clean_subjects[0] if clean_subjects else "")
            clean_title = f"{sub_name} Exam Paper" if sub_name else "Exam Paper" 

        from .pdf_export import format_friendly_version_name

        friendly_label, _ = format_friendly_version_name(
            version.version_label,
            proficiency_tier=version.proficiency_tier,
            proficiency_label=version.proficiency_label,
            variant_index=version.variant_index,
        )
        print_data = {
            "paper_id": paper.id,
            "title": clean_title or "Exam Paper",
            "school_name": school_name or "",
            "instructions": paper.instructions or "",
            "version_label": version.version_label or "A",
            "proficiency_tier": version.proficiency_tier,
            "proficiency_label": version.proficiency_label or "",
            "variant_index": version.variant_index,
            "friendly_label": friendly_label,
            "duration_minutes": paper.duration_minutes or 60,
            "total_question_count": paper.total_question_count or len(version.question_snapshot),
            "subjects": clean_subjects or [],
            "total_marks": version.total_marks or 0,
            "question_count": len(version.question_snapshot),
            "questions": formatted_questions,
        }

        serializer = PaperPrintSerializer(print_data)
        res_data = dict(serializer.data)

        # Enhance with academic sections and metadata from PaperPublishingService
        try:
            from .publishing import PaperPublishingService
            pub_service = PaperPublishingService()
            published = pub_service.generate_student_exam_paper(version)
            res_data["sections"] = published.get("sections", [])
            res_data["watermark"] = published.get("watermark", "")
            res_data["student_metadata_fields"] = published.get("student_metadata_fields", [])
            res_data["output_language"] = published.get("output_language", "en")
            res_data["header_labels"] = published.get("header_labels")
        except Exception:
            pass

        return Response(res_data, status=status.HTTP_200_OK)


class PaperVersionAnswerKeyView(APIView):
    """
    GET /api/papers/{id}/versions/{version_id}/answer-key/

    Returns synchronized teacher answer key, model solutions, and marking scheme
    for the finalized paper version.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, pk, version_pk):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        version = paper.versions.filter(pk=version_pk).first()
        if not version:
            return Response({"detail": "Paper version not found."}, status=status.HTTP_404_NOT_FOUND)

        from .publishing import PaperPublishingService
        service = PaperPublishingService()
        key_data = service.generate_teacher_answer_key(version)
        return Response(key_data, status=status.HTTP_200_OK)


class PaperVersionDocxExportView(APIView):
    """
    GET /api/papers/{id}/versions/{version_id}/export-docx/

    Downloads the finalized examination paper or teacher answer key as a
    formatted Microsoft Word (.docx) file.

    Query Parameters:
    - target: 'paper' (default) or 'answer-key'
    - lines_per_mark: integer (default: 2) - Universal blank answer lines per mark
    - overrides: JSON-encoded dictionary of {question_id: line_count}
    - line_style: 'dotted' (default) or 'solid'
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, pk, version_pk):
        import json
        from django.http import HttpResponse

        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        version = paper.versions.filter(pk=version_pk).first()
        if not version:
            return Response({"detail": "Paper version not found."}, status=status.HTTP_404_NOT_FOUND)

        target = request.query_params.get("target", "paper").lower()
        try:
            lines_per_mark = int(request.query_params.get("lines_per_mark", 2))
        except (ValueError, TypeError):
            lines_per_mark = 2

        line_style = request.query_params.get("line_style", "dotted")

        # Parse overrides if passed
        raw_overrides = request.query_params.get("overrides", "{}")
        try:
            overrides = json.loads(raw_overrides) if isinstance(raw_overrides, str) else dict(raw_overrides)
        except Exception:
            overrides = {}

        from .docx_export import ExamPaperDocxService
        from .pdf_export import format_friendly_version_name
        service = ExamPaperDocxService()

        clean_title = service.clean_paper_title(paper.title, subjects=paper.subjects)
        safe_title = re.sub(r"[^a-zA-Z0-9_\-]+", "_", clean_title).strip("_")
        safe_title = re.sub(r"_+", "_", safe_title) or "Exam"
        _, v_slug = format_friendly_version_name(
            version.version_label,
            proficiency_tier=version.proficiency_tier,
            proficiency_label=version.proficiency_label,
            variant_index=version.variant_index,
        )

        if target == "answer-key":
            buf = service.generate_answer_key(version)
            filename = f"{safe_title}_{v_slug}_Answer_Key.docx"
        else:
            buf = service.generate_student_paper(
                version=version,
                lines_per_mark=lines_per_mark,
                question_line_overrides=overrides,
                line_style=line_style,
            )
            filename = f"{safe_title}_{v_slug}_Question_Paper.docx"

        response = HttpResponse(
            buf.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response["X-Filename"] = filename
        return response


class PaperVersionPdfExportView(APIView):
    """
    GET /api/papers/{id}/versions/{version_id}/export-pdf/

    Downloads an individual PaperVersion (or its Answer Key) as a compact,
    board-grade A4 PDF built with PyMuPDF Story + font subsetting (~25-60 KB, <5 MB RAM).
    Query Parameters:
    - target: 'paper' (default) or 'answer-key'
    - lines_per_mark: integer (default: 2)
    - overrides: JSON-encoded dict of {question_id: line_count}
    - line_style: 'dotted' (default), 'dashed', or 'solid'
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, pk, version_pk):
        import json

        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        version = paper.versions.filter(pk=version_pk).first()
        if not version:
            return Response({"detail": "Paper version not found."}, status=status.HTTP_404_NOT_FOUND)

        target = request.query_params.get("target", "paper").lower().strip()
        if target == "answer-key" and not (
            request.user.has_capability("CREATE_PAPER") or request.user.has_capability("ASSIGN_TEST")
        ):
            return Response(
                {"detail": "You do not have permission to download answer keys."},
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            lines_per_mark = max(0, min(6, int(request.query_params.get("lines_per_mark", 2))))
        except (ValueError, TypeError):
            lines_per_mark = 2

        line_style = request.query_params.get("line_style", "dashed")
        raw_overrides = request.query_params.get("overrides", "{}")
        try:
            overrides = json.loads(raw_overrides) if isinstance(raw_overrides, str) else dict(raw_overrides)
        except Exception:
            overrides = {}

        from .pdf_export import ExamPaperPdfService, build_paper_export_filename

        _, filename = build_paper_export_filename(
            paper.title,
            version.version_label,
            subjects=paper.subjects,
            target="answer-key" if target == "answer-key" else "paper",
            ext="pdf",
            proficiency_tier=version.proficiency_tier,
            proficiency_label=version.proficiency_label,
            variant_index=version.variant_index,
        )

        service = ExamPaperPdfService()
        if target == "answer-key":
            buf = service.generate_answer_key(version)
        else:
            buf = service.generate_student_paper(
                version=version,
                lines_per_mark=lines_per_mark,
                question_line_overrides=overrides,
                line_style=line_style,
            )

        response = HttpResponse(buf.getvalue(), content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response["X-Filename"] = filename
        return response



# ---------------------------------------------------------------------------
# 10. Deliveries List & Detail Views
# ---------------------------------------------------------------------------

class DeliveryListView(APIView):
    """
    GET /api/deliveries/

    Scoped list:
    - Student sees only their own assigned deliveries.
    - Teacher sees deliveries they created.
    - School Admin sees school deliveries.
    - Super Admin sees all deliveries.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        deliveries = get_scoped_deliveries(request.user)
        serializer = DeliverySerializer(deliveries, many=True, context={"request": request})
        return Response(serializer.data, status=status.HTTP_200_OK)


class DeliveryDetailView(APIView):
    """
    GET /api/deliveries/{id}/
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        delivery = get_scoped_deliveries(request.user).filter(pk=pk).first()
        if not delivery:
            return Response({"detail": "Delivery not found."}, status=status.HTTP_404_NOT_FOUND)
        serializer = DeliverySerializer(delivery, context={"request": request})
        return Response(serializer.data, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# 11. Multimodal PDF Inspector (Fast Path for Teachers)
# ---------------------------------------------------------------------------

class PaperPdfInspectView(APIView):
    """
    POST /api/papers/inspect-pdf/
    Inspects teacher-uploaded PDF in-memory, extracting text, headings, and embedded figures.
    Returns thumbnails and inspection token for the frontend Figure Picker in 1-2 seconds.
    """
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        if not request.user.has_capability("CREATE_PAPER"):
            return Response(
                {"detail": "You do not have the 'CREATE_PAPER' capability required for this action."},
                status=status.HTTP_403_FORBIDDEN,
            )

        file_obj = request.FILES.get("file")
        if not file_obj:
            return Response({"detail": "No PDF file provided."}, status=status.HTTP_400_BAD_REQUEST)

        if not file_obj.name.lower().endswith(".pdf"):
            return Response({"detail": "Only PDF files are supported."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            import os
            from papers.services.async_inspector import stream_upload_to_tempfile
            from content_ingestion.canonical_service import inspect_paper_pdf_with_dedup

            temp_path = stream_upload_to_tempfile(file_obj)
            try:
                summary, _canonical_doc, _match_type = inspect_paper_pdf_with_dedup(
                    file_path=temp_path,
                    filename=file_obj.name,
                    user=request.user,
                    full_scan=False,
                )
            finally:
                if os.path.exists(temp_path):
                    try:
                        os.remove(temp_path)
                    except Exception:
                        pass
            return Response(summary, status=status.HTTP_200_OK)
        except Exception as e:
            import logging
            logger = logging.getLogger(__name__)
            logger.error(f"PDF inspection error: {e}", exc_info=True)
            return Response(
                {"detail": f"Failed to inspect PDF: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class PaperPdfAsyncInspectView(APIView):
    """
    POST /api/papers/inspect-pdf-async/

    Streams PDF to disk and launches a RAM-safe full-document background scanner
    supporting 100+ page handwritten/scanned PDFs without HTTP timeout or 512MB OOM.
    """

    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        if not request.user.has_capability("CREATE_PAPER"):
            return Response(
                {"detail": "You do not have the 'CREATE_PAPER' capability required for this action."},
                status=status.HTTP_403_FORBIDDEN,
            )

        file_obj = request.FILES.get("file")
        if not file_obj:
            return Response({"detail": "No PDF file provided."}, status=status.HTTP_400_BAD_REQUEST)

        if not file_obj.name.lower().endswith(".pdf"):
            return Response({"detail": "Only PDF files are supported."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            from papers.services.async_inspector import (
                AsyncPdfInspectionRunner,
                serialize_inspection_job,
            )

            job, _ = AsyncPdfInspectionRunner.start_job(
                file_obj=file_obj,
                user=request.user,
            )
            return Response(serialize_inspection_job(job), status=status.HTTP_202_ACCEPTED)
        except Exception as exc:
            logger.error(f"Async PDF inspection start error: {exc}", exc_info=True)
            return Response(
                {"detail": f"Failed to inspect PDF: {str(exc)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class PaperPdfInspectJobStatusView(APIView):
    """
    GET /api/papers/inspect-jobs/<job_id>/

    Returns live page-by-page PDF scan / OCR progress and complete inspection
    payload once `status == 'COMPLETED'`.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, job_id):
        if not request.user.has_capability("CREATE_PAPER"):
            return Response(
                {"detail": "You do not have the 'CREATE_PAPER' capability required for this action."},
                status=status.HTTP_403_FORBIDDEN,
            )

        from papers.models import PdfInspectionJob
        from papers.services.async_inspector import serialize_inspection_job

        job = PdfInspectionJob.objects.filter(pk=job_id, created_by=request.user).first()
        if not job:
            return Response({"detail": "Inspection job not found."}, status=status.HTTP_404_NOT_FOUND)

        return Response(serialize_inspection_job(job, include_result=True), status=status.HTTP_200_OK)


class PaperPdfInspectCancelView(APIView):
    """
    POST /api/papers/inspect-jobs/<job_id>/cancel/

    Marks an active PDF inspection job as CANCELLED so the background scanner
    stops Gemini Vision OCR calls immediately, removes the temp file, and frees RAM.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, job_id):
        from papers.models import GenerationJobStatus, PdfInspectionJob
        from papers.services.async_inspector import serialize_inspection_job

        job = PdfInspectionJob.objects.filter(pk=job_id, created_by=request.user).first()
        if not job:
            return Response({"detail": "Inspection job not found."}, status=status.HTTP_404_NOT_FOUND)

        if job.status in (GenerationJobStatus.QUEUED, GenerationJobStatus.RUNNING):
            job.status = GenerationJobStatus.CANCELLED
            job.current_stage = "PDF scan cancelled by user."
            job.eta_seconds = 0
            job.completed_at = timezone.now()
            job.save(update_fields=["status", "current_stage", "eta_seconds", "completed_at", "updated_at"])

        return Response(serialize_inspection_job(job), status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# 16. Dedicated Diagram Asset Streaming View (Zero Broken Images)
# ---------------------------------------------------------------------------

class PaperDiagramAssetView(APIView):
    """
    GET /api/papers/diagram-asset/<figure_id>/

    Directly streams diagram image bytes with client caching headers.
    Completely bypasses Google Drive cross-origin third-party cookie restrictions,
    ensuring 100% reliable rendering in both Review Page and Printable Sheets.
    """
    permission_classes = [AllowAny]

    def get(self, request, figure_id):
        import base64
        import os
        from django.conf import settings
        from papers.services.pdf_harvester import PdfInspectionService
        from papers.models import Paper, PaperVersion

        store_local = getattr(settings, "STORE_DIAGRAMS_LOCAL", settings.DEBUG)
        disk_path = os.path.join(settings.MEDIA_ROOT, "diagrams", f"{figure_id}.png")

        # Level 1: Check persistent local disk cache (if local storage enabled)
        if store_local and os.path.exists(disk_path):
            try:
                with open(disk_path, "rb") as f:
                    img_bytes = f.read()
                if img_bytes:
                    response = HttpResponse(img_bytes, content_type="image/png")
                    response["Cache-Control"] = "public, max-age=86400, immutable"
                    response["Access-Control-Allow-Origin"] = "*"
                    return response
            except Exception:
                pass

        # Level 2: Check RAM inspection cache
        img_bytes = PdfInspectionService.get_figure_bytes(figure_id)
        if img_bytes:
            if store_local:
                try:
                    os.makedirs(os.path.dirname(disk_path), exist_ok=True)
                    with open(disk_path, "wb") as f:
                        f.write(img_bytes)
                except Exception:
                    pass
            response = HttpResponse(img_bytes, content_type="image/png")
            response["Cache-Control"] = "public, max-age=86400, immutable"
            response["Access-Control-Allow-Origin"] = "*"
            return response

        # Level 3: Look up Paper or PaperVersion record to get Google Drive File ID or Thumbnail Base64
        drive_file_id = ""
        thumb_b64 = ""

        paper = Paper.objects.filter(specifications__icontains=figure_id).first()
        if paper and paper.specifications:
            diagrams = paper.specifications.get("attached_diagrams") or []
            target_diag = next((d for d in diagrams if d.get("figure_id") == figure_id), None)
            if target_diag:
                drive_file_id = target_diag.get("drive_file_id") or ""
                thumb_b64 = target_diag.get("thumbnail_b64") or ""

        # If not in paper specifications, search PaperVersion question snapshots
        if not drive_file_id and not thumb_b64:
            p_ver = PaperVersion.objects.filter(question_snapshot__icontains=figure_id).first()
            if p_ver and p_ver.question_snapshot:
                for q in p_ver.question_snapshot:
                    d = q.get("diagram")
                    if d and d.get("figure_id") == figure_id:
                        drive_file_id = d.get("drive_file_id") or d.get("file_id") or ""
                        thumb_b64 = d.get("thumbnail_b64") or ""
                        break

        # If not in PaperVersion, search CanonicalPdfDocument (e.g. reused diagrams from Data Ingestion or earlier papers)
        if not drive_file_id and not thumb_b64:
            from content_ingestion.models import CanonicalPdfDocument
            from content_ingestion.canonical_service import _extract_drive_file_id

            canon_doc = CanonicalPdfDocument.objects.filter(diagrams_json__icontains=figure_id).first()
            if canon_doc and canon_doc.diagrams_json:
                for d in canon_doc.diagrams_json:
                    if isinstance(d, dict) and str(d.get("figure_id") or "") == str(figure_id):
                        drive_file_id = (
                            d.get("drive_file_id")
                            or _extract_drive_file_id(d.get("web_view_link") or "")
                            or _extract_drive_file_id(d.get("image_url") or "")
                            or ""
                        )
                        thumb_b64 = d.get("thumbnail_b64") or ""
                        break

        # Stream directly from Google Drive (cloud storage in production)
        if drive_file_id:
            try:
                from content_ingestion.storage.drive_client import GoogleDriveClient
                drive_client = GoogleDriveClient()
                if drive_client.is_configured:
                    img_bytes = drive_client.download_bytes(drive_file_id)
                    if img_bytes:
                        if store_local:
                            try:
                                os.makedirs(os.path.dirname(disk_path), exist_ok=True)
                                with open(disk_path, "wb") as f:
                                    f.write(img_bytes)
                            except Exception:
                                pass
                        response = HttpResponse(img_bytes, content_type="image/png")
                        response["Cache-Control"] = "public, max-age=86400, immutable"
                        response["Access-Control-Allow-Origin"] = "*"
                        return response
            except Exception as drive_err:
                logger.warning(f"Failed to fetch {figure_id} from Drive: {drive_err}")

        # Level 4: Base64 thumbnail fallback from stored metadata
        if thumb_b64:
            try:
                if "," in thumb_b64:
                    thumb_b64 = thumb_b64.split(",", 1)[1]
                thumb_bytes = base64.b64decode(thumb_b64)
                if thumb_bytes:
                    response = HttpResponse(thumb_bytes, content_type="image/jpeg")
                    response["Cache-Control"] = "public, max-age=86400, immutable"
                    response["Access-Control-Allow-Origin"] = "*"
                    return response
            except Exception:
                pass

        # Level 5: Check if figure_id itself might be a direct Google Drive file ID
        try:
            from content_ingestion.storage.drive_client import GoogleDriveClient
            drive_client = GoogleDriveClient()
            if drive_client.is_configured:
                img_bytes = drive_client.download_bytes(figure_id)
                if img_bytes:
                    response = HttpResponse(img_bytes, content_type="image/png")
                    response["Cache-Control"] = "public, max-age=86400, immutable"
                    response["Access-Control-Allow-Origin"] = "*"
                    return response
        except Exception:
            pass

        return HttpResponse(status=status.HTTP_404_NOT_FOUND)


class PaperAsyncGenerateView(APIView):
    """
    POST /api/papers/{id}/generate-async/

    Starts a paced background question-generation job for PDF papers so large
    documents (35-100+ pages) never hit HTTP timeouts or Gemini RPM bursts.
    Returns HTTP 202 with `job_id` immediately for live frontend polling.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        if not request.user.has_capability("CREATE_PAPER") and not request.user.has_capability(
            "GENERATE_SELECT_QUESTIONS"
        ):
            return Response(
                {"detail": "You do not have permission to generate questions for papers."},
                status=status.HTTP_403_FORBIDDEN,
            )

        req_serializer = SelectQuestionsRequestSerializer(data=request.data)
        req_serializer.is_valid(raise_exception=True)

        from papers.services.async_generator import (
            AsyncPaperGenerationRunner,
            serialize_generation_job,
        )

        _persist_paper_output_language(paper, req_serializer.validated_data.get("output_language"))

        job = AsyncPaperGenerationRunner.start_job(
            paper=paper,
            user=request.user,
            constraints_data=req_serializer.validated_data,
        )
        return Response(serialize_generation_job(job), status=status.HTTP_202_ACCEPTED)


class PaperGenerationJobStatusView(APIView):
    """
    GET /api/papers/{id}/generation-jobs/{job_id}/

    Returns live chunk progress, stage message, ETA, and finalized questions
    once `status == 'COMPLETED'`.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, pk, job_id):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        from papers.models import PaperGenerationJob
        from papers.services.async_generator import serialize_generation_job

        job = PaperGenerationJob.objects.filter(pk=job_id, paper=paper).first()
        if not job:
            return Response({"detail": "Generation job not found."}, status=status.HTTP_404_NOT_FOUND)

        return Response(
            serialize_generation_job(job, include_questions=True),
            status=status.HTTP_200_OK,
        )


class PaperGenerationJobCancelView(APIView):
    """
    POST /api/papers/{id}/generation-jobs/{job_id}/cancel/

    Stops an active question-generation or multi-tier job cleanly so Gemini calls
    stop immediately and Render RAM is freed WITHOUT deleting any uploaded PDF data,
    extracted text/diagrams, or already-created PaperVersions.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk, job_id):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        from papers.models import GenerationJobStatus, PaperGenerationJob
        from papers.services.async_generator import serialize_generation_job

        job = PaperGenerationJob.objects.select_related("paper").filter(pk=job_id, paper=paper).first()
        if not job:
            return Response({"detail": "Generation job not found."}, status=status.HTTP_404_NOT_FOUND)

        if job.status in (GenerationJobStatus.QUEUED, GenerationJobStatus.RUNNING):
            job.status = GenerationJobStatus.CANCELLED
            job.current_stage = "Cancelled by user — uploaded PDF & settings kept."
            job.eta_seconds = 0
            job.completed_at = timezone.now()
            job.save(update_fields=["status", "current_stage", "eta_seconds", "completed_at", "updated_at"])

        return Response(serialize_generation_job(job), status=status.HTTP_200_OK)


class PaperTieredAsyncGenerateView(APIView):
    """
    POST /api/papers/{id}/generate-tiered-async/

    Starts a multi-tier, multi-variant paper generation background job for either
    already-scanned PDFs or Curriculum Syllabus papers. Returns 202 with `job_id`.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        if not request.user.has_capability("CREATE_PAPER") and not request.user.has_capability(
            "GENERATE_SELECT_QUESTIONS"
        ):
            return Response(
                {"detail": "You do not have permission to generate tiered papers."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = TieredGenerateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        v_data = serializer.validated_data
        constraints_payload = dict(v_data.get("constraints") or {})
        _persist_paper_output_language(paper, constraints_payload.get("output_language"))

        from papers.services.async_generator import serialize_generation_job
        from papers.services.tiered_generation import AsyncTieredGenerationRunner

        job = AsyncTieredGenerationRunner.start_job(
            paper=paper,
            user=request.user,
            tier_configs=v_data["tier_configs"],
            constraints_data=constraints_payload,
            auto_finalize=v_data.get("auto_finalize", True),
        )
        return Response(serialize_generation_job(job), status=status.HTTP_202_ACCEPTED)


class PaperFinalizeAllVersionsView(APIView):
    """
    POST /api/papers/{id}/finalize-all/

    Approves and finalizes all DRAFT PaperVersions on a Paper (or for one tier)
    in a single action so large multi-variant sets can be delivered right away.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        if not request.user.has_capability("CREATE_PAPER"):
            return Response(
                {"detail": "You do not have the 'CREATE_PAPER' capability required to finalize versions."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = FinalizeAllVersionsSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        target_tier = serializer.validated_data.get("proficiency_tier")

        qs = paper.versions.filter(status=VersionStatus.DRAFT)
        if target_tier is not None:
            qs = qs.filter(proficiency_tier=target_tier)

        updated_ids = list(qs.values_list("id", flat=True))
        if updated_ids:
            with transaction.atomic():
                PaperVersion.objects.filter(pk__in=updated_ids).update(
                    status=VersionStatus.FINALIZED,
                    updated_at=timezone.now(),
                )
                if paper.status != PaperStatus.FINALIZED:
                    paper.status = PaperStatus.FINALIZED
                    paper.save(update_fields=["status", "updated_at"])

                log_action(
                    user=request.user,
                    action="paper.versions_finalized_bulk",
                    target=paper,
                    metadata={
                        "paper_id": paper.id,
                        "proficiency_tier": target_tier,
                        "finalized_count": len(updated_ids),
                    },
                )

        return Response(
            {
                "paper_id": paper.id,
                "finalized_count": len(updated_ids),
                "paper": PaperDetailSerializer(paper).data,
            },
            status=status.HTTP_200_OK,
        )


class PaperTierCoverageView(APIView):
    """
    GET /api/papers/{id}/tier-coverage/?class_section_id=1&student_ids=1,2,3

    Returns matched vs missing student tiers for a class/selection against the Paper's
    existing finalized versions, without raising errors on uncovered tiers.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        if not request.user.has_capability("ASSIGN_TEST") and not request.user.has_capability("CREATE_PAPER"):
            return Response(
                {"detail": "You do not have permission to inspect paper delivery coverage."},
                status=status.HTTP_403_FORBIDDEN,
            )

        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        class_section = None
        raw_class_id = request.query_params.get("class_section_id") or request.query_params.get("class_id")
        if raw_class_id:
            try:
                cs_id = int(raw_class_id)
            except (TypeError, ValueError):
                return Response({"detail": "Invalid class_section_id."}, status=status.HTTP_400_BAD_REQUEST)
            from schools.models import ClassSection  # noqa: PLC0415

            class_section = ClassSection.objects.filter(pk=cs_id).first()
            if not class_section:
                return Response({"detail": "Specified class section does not exist."}, status=status.HTTP_404_NOT_FOUND)

        raw_student_ids = request.query_params.get("student_ids", "")
        student_ids: list[int] = []
        if raw_student_ids.strip():
            for chunk in raw_student_ids.split(","):
                chunk = chunk.strip()
                if chunk.isdigit():
                    student_ids.append(int(chunk))

        from papers.services.tiered_delivery import compute_tier_coverage

        try:
            report = compute_tier_coverage(
                paper=paper,
                user=request.user,
                class_section=class_section,
                student_ids=student_ids or None,
            )
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(report, status=status.HTTP_200_OK)


class PaperTieredDeliverView(APIView):
    """
    POST /api/papers/{id}/deliver-tiered/

    Randomly assigns finalized paraphrased versions within each student's exact
    proficiency_tier (ONLINE mode), or creates customizable PRINT Delivery packs.
    Returns matched dispatch results + non-blocking remaining_unmatched_tiers info.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not request.user.has_capability("ASSIGN_TEST"):
            return Response(
                {"detail": "You do not have the 'ASSIGN_TEST' capability required for this action."},
                status=status.HTTP_403_FORBIDDEN,
            )

        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = TieredDeliveryCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        from papers.services.tiered_delivery import execute_tiered_delivery

        try:
            result = execute_tiered_delivery(
                paper=paper,
                user=request.user,
                validated_data=serializer.validated_data,
            )
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        deliveries_data = DeliverySerializer(
            result["deliveries"],
            many=True,
            context={"request": request},
        ).data

        return Response(
            {
                "batch_id": result["batch_id"],
                "mode": result["mode"],
                "deliveries_count": len(deliveries_data),
                "deliveries": deliveries_data,
                "assigned_students_total": result["assigned_students_total"],
                "already_skipped_count": result.get("already_skipped_count", 0),
                "tier_allocations": result["tier_allocations"],
                "remaining_unmatched_tiers": result["remaining_unmatched_tiers"],
                "remaining_unmatched_students_count": result["remaining_unmatched_students_count"],
            },
            status=status.HTTP_201_CREATED,
        )


def _resolve_export_versions(
    paper: Paper,
    *,
    batch_id: str = "",
    raw_vids: Any = None,
    raw_tiers: Any = None,
    include_drafts: bool = False,
) -> Tuple[Optional[List[PaperVersion]], Optional[str]]:
    """
    Shared version resolution helper for both synchronous and async ZIP print packs.
    Returns `(versions_list, error_detail_or_none)`.
    """
    qs = paper.versions.select_related("paper", "paper__school").order_by("proficiency_tier", "variant_index", "id")

    batch_clean = (batch_id or "").strip()
    if batch_clean:
        try:
            batch_ver_ids = list(
                Delivery.objects.filter(
                    paper_version__paper=paper,
                    batch_id=batch_clean,
                ).values_list("paper_version_id", flat=True)
            )
        except Exception:
            return None, "Invalid batch_id UUID."
        qs = qs.filter(id__in=batch_ver_ids)
    else:
        parsed_vids: List[int] = []
        if isinstance(raw_vids, (list, tuple)):
            for x in raw_vids:
                if str(x).strip().isdigit():
                    parsed_vids.append(int(str(x).strip()))
        elif isinstance(raw_vids, str) and raw_vids.strip():
            parsed_vids = [int(x.strip()) for x in raw_vids.split(",") if x.strip().isdigit()]

        if parsed_vids:
            qs = qs.filter(id__in=parsed_vids)
        elif not include_drafts:
            finalized_qs = qs.filter(status=VersionStatus.FINALIZED)
            if finalized_qs.exists():
                qs = finalized_qs

        parsed_tiers: List[int] = []
        if isinstance(raw_tiers, (list, tuple)):
            for x in raw_tiers:
                if str(x).strip().isdigit():
                    parsed_tiers.append(int(str(x).strip()))
        elif isinstance(raw_tiers, str) and raw_tiers.strip():
            parsed_tiers = [int(x.strip()) for x in raw_tiers.split(",") if x.strip().isdigit()]

        if parsed_tiers:
            qs = qs.filter(proficiency_tier__in=parsed_tiers)

    return list(qs), None


class PaperTieredZipExportView(APIView):
    """
    GET /api/papers/{id}/export-tiered-zip/

    Disk-backed ZIP Print Pack export (supports format=pdf or format=docx).
    Query params:
    - pack_format: 'docx' (default for legacy callers) or 'pdf'
    - batch_id: optional UUID of a tiered Delivery batch
    - version_ids: optional comma-separated PaperVersion IDs
    - tiers: optional comma-separated tiers (e.g. '2,5,6,10')
    - include_keys: '1' (default) or '0'
    - lines_per_mark: integer (default 2)
    - line_style: 'dotted' (default), 'dashed', or 'solid'
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        from .services.pack_export import build_print_pack_zip_to_disk

        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        if not request.user.has_capability("CREATE_PAPER") and not request.user.has_capability("ASSIGN_TEST"):
            return Response(
                {"detail": "You do not have permission to export tiered print packs."},
                status=status.HTTP_403_FORBIDDEN,
            )

        versions, err = _resolve_export_versions(
            paper,
            batch_id=request.query_params.get("batch_id") or "",
            raw_vids=request.query_params.get("version_ids") or "",
            raw_tiers=request.query_params.get("tiers") or "",
            include_drafts=str(request.query_params.get("include_drafts", "0")).lower() in ("1", "true", "yes"),
        )
        if err:
            return Response({"detail": err}, status=status.HTTP_400_BAD_REQUEST)
        if not versions:
            return Response(
                {"detail": "No matching paper versions found for ZIP print pack export."},
                status=status.HTTP_404_NOT_FOUND,
            )

        export_format = (
            request.query_params.get("pack_format")
            or request.query_params.get("export_format")
            or "docx"
        ).lower().strip()
        include_keys = str(request.query_params.get("include_keys", "1")).lower() not in ("0", "false", "no")
        try:
            lines_per_mark = max(0, min(6, int(request.query_params.get("lines_per_mark", 2))))
        except (ValueError, TypeError):
            lines_per_mark = 2
        line_style = request.query_params.get("line_style", "dotted")

        zip_path, zip_filename, _ = build_print_pack_zip_to_disk(
            paper=paper,
            versions=versions,
            export_format=export_format,
            include_keys=include_keys,
            lines_per_mark=lines_per_mark,
            line_style=line_style,
        )
        try:
            with open(zip_path, "rb") as zf_in:
                payload = zf_in.read()
        finally:
            if os.path.exists(zip_path):
                try:
                    os.remove(zip_path)
                except OSError:
                    pass

        response = HttpResponse(payload, content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="{zip_filename}"'
        response["X-Filename"] = zip_filename
        return response


class PaperPackAsyncExportView(APIView):
    """
    POST /api/papers/{id}/export-pack-async/

    Starts a low-RAM background PaperExportJob writing PDFs (or DOCXs) sequentially
    onto disk so 50-100+ sets never exhaust Render RAM or hit HTTP request timeouts.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        from .services.pack_export import AsyncPackExportRunner

        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        if not request.user.has_capability("CREATE_PAPER") and not request.user.has_capability("ASSIGN_TEST"):
            return Response(
                {"detail": "You do not have permission to export print packs."},
                status=status.HTTP_403_FORBIDDEN,
            )

        data = request.data or {}
        versions, err = _resolve_export_versions(
            paper,
            batch_id=str(data.get("batch_id") or ""),
            raw_vids=data.get("version_ids"),
            raw_tiers=data.get("tiers"),
            include_drafts=bool(data.get("include_drafts", True)),
        )
        if err:
            return Response({"detail": err}, status=status.HTTP_400_BAD_REQUEST)
        if not versions:
            return Response(
                {"detail": "No matching paper versions found to bundle."},
                status=status.HTTP_404_NOT_FOUND,
            )

        export_format = str(data.get("format") or "pdf").lower().strip()
        if export_format not in ("pdf", "docx"):
            export_format = "pdf"
        include_keys = bool(data.get("include_keys", True))
        try:
            lines_per_mark = max(0, min(6, int(data.get("lines_per_mark", 2))))
        except (ValueError, TypeError):
            lines_per_mark = 2
        line_style = str(data.get("line_style") or "dotted")

        job = AsyncPackExportRunner.start_job(
            paper=paper,
            user=request.user,
            versions=versions,
            export_format=export_format,
            include_keys=include_keys,
            lines_per_mark=lines_per_mark,
            line_style=line_style,
        )
        return Response(
            {
                "job_id": str(job.id),
                "paper_id": paper.id,
                "status": job.status,
                "export_format": job.export_format,
                "total_items": job.total_items,
                "completed_items": 0,
                "progress_percent": 0,
                "current_stage": job.current_stage,
            },
            status=status.HTTP_202_ACCEPTED,
        )


class PaperExportJobStatusView(APIView):
    """GET /api/papers/{id}/export-jobs/{job_id}/"""

    permission_classes = [IsAuthenticated]

    def get(self, request, pk, job_id):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        job = PaperExportJob.objects.filter(pk=job_id, paper=paper).first()
        if not job:
            return Response({"detail": "Export job not found."}, status=status.HTTP_404_NOT_FOUND)

        if job.status in (GenerationJobStatus.QUEUED, GenerationJobStatus.RUNNING):
            last_hb = job.updated_at or job.started_at or job.created_at
            stale_sec = (timezone.now() - last_hb).total_seconds() if last_hb else 0
            if stale_sec > 240:
                job.status = GenerationJobStatus.FAILED
                job.error_message = "Export interrupted due to server restart. Please try again."
                job.current_stage = "Interrupted (server restarted)."
                job.completed_at = timezone.now()
                job.save(update_fields=["status", "error_message", "current_stage", "completed_at", "updated_at"])

        total = max(1, job.total_items)
        pct = 100 if job.status == GenerationJobStatus.COMPLETED else min(99, int((job.completed_items / total) * 100))
        return Response(
            {
                "job_id": str(job.id),
                "paper_id": paper.id,
                "status": job.status,
                "export_format": job.export_format,
                "total_items": job.total_items,
                "completed_items": job.completed_items,
                "progress_percent": pct,
                "current_stage": job.current_stage,
                "filename": job.filename,
                "file_size_bytes": job.file_size_bytes,
                "error_message": job.error_message,
            },
            status=status.HTTP_200_OK,
        )


class PaperExportJobCancelView(APIView):
    """POST /api/papers/{id}/export-jobs/{job_id}/cancel/"""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk, job_id):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        job = PaperExportJob.objects.filter(pk=job_id, paper=paper).first()
        if not job:
            return Response({"detail": "Export job not found."}, status=status.HTTP_404_NOT_FOUND)

        if job.status in (GenerationJobStatus.QUEUED, GenerationJobStatus.RUNNING):
            job.status = GenerationJobStatus.CANCELLED
            job.current_stage = "Export cancelled by user."
            job.completed_at = timezone.now()
            job.save(update_fields=["status", "current_stage", "completed_at", "updated_at"])

        if job.file_path and os.path.exists(job.file_path):
            try:
                os.remove(job.file_path)
            except OSError:
                pass

        return Response(
            {"job_id": str(job.id), "status": job.status, "current_stage": job.current_stage},
            status=status.HTTP_200_OK,
        )


class PaperExportJobDownloadView(APIView):
    """
    GET /api/papers/{id}/export-jobs/{job_id}/download/

    Streams the completed on-disk ZIP file in 64 KB chunks via FileResponse so Render
    memory stays near zero regardless of how many PDF sets are bundled.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, pk, job_id):
        from django.http import FileResponse

        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        job = PaperExportJob.objects.filter(pk=job_id, paper=paper).first()
        if not job:
            return Response({"detail": "Export job not found."}, status=status.HTTP_404_NOT_FOUND)

        if job.status != GenerationJobStatus.COMPLETED:
            return Response(
                {"detail": f"Export is not ready yet (status: {job.status})."},
                status=status.HTTP_409_CONFLICT,
            )

        if not job.file_path or not os.path.exists(job.file_path):
            return Response(
                {"detail": "Export file has expired or server restarted. Please bundle again."},
                status=status.HTTP_410_GONE,
            )

        filename = job.filename or f"Paper_{paper.id}_Print_Pack.zip"
        resp = FileResponse(
            open(job.file_path, "rb"),
            as_attachment=True,
            filename=filename,
            content_type="application/zip",
        )
        resp["X-Filename"] = filename
        return resp


class PaperDeliverySummaryView(APIView):
    """
    GET /api/papers/{id}/delivery-summary/

    Groups all deliveries for a Paper by tiered dispatch `batch_id` (plus individual deliveries)
    so teachers can view class-wide tier distribution, assigned headcount, and attempt progress.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        if not request.user.has_capability("CREATE_PAPER") and not request.user.has_capability("ASSIGN_TEST"):
            return Response(
                {"detail": "You do not have permission to view paper delivery summaries."},
                status=status.HTTP_403_FORBIDDEN,
            )

        deliveries = list(
            get_scoped_deliveries(request.user)
            .filter(paper_version__paper=paper)
            .select_related("paper_version", "target_class")
            .prefetch_related("assigned_students", "attempts")
            .order_by("-created_at", "paper_version__proficiency_tier", "paper_version__variant_index")
        )

        from collections import OrderedDict
        from users.tiers import get_proficiency_label

        groups: "OrderedDict[str, dict]" = OrderedDict()
        for d in deliveries:
            key = str(d.batch_id) if d.batch_id else f"single-{d.id}"
            if key not in groups:
                groups[key] = {
                    "batch_key": key,
                    "batch_id": str(d.batch_id) if d.batch_id else None,
                    "is_tiered_batch": bool(d.batch_id),
                    "mode": d.mode,
                    "target_class_id": d.target_class_id,
                    "target_class_name": getattr(d.target_class, "name", None),
                    "created_at": d.created_at,
                    "deliveries_count": 0,
                    "assigned_students_total": 0,
                    "attempts_submitted_total": 0,
                    "tiers": {},
                    "deliveries": [],
                }
            grp = groups[key]
            assigned_cnt = len(d.assigned_students.all())
            submitted_cnt = sum(
                1 for a in d.attempts.all() if a.status in ("SUBMITTED", "EVALUATED")
            )
            grp["deliveries_count"] += 1
            grp["assigned_students_total"] += assigned_cnt
            grp["attempts_submitted_total"] += submitted_cnt

            t_num = d.paper_version.proficiency_tier
            if t_num is not None:
                if t_num not in grp["tiers"]:
                    grp["tiers"][t_num] = {
                        "tier": t_num,
                        "label": get_proficiency_label(t_num),
                        "sets_count": 0,
                        "students_count": 0,
                    }
                grp["tiers"][t_num]["sets_count"] += 1
                grp["tiers"][t_num]["students_count"] += assigned_cnt

            grp["deliveries"].append(
                {
                    "id": d.id,
                    "paper_version": d.paper_version_id,
                    "version_label": d.paper_version.version_label,
                    "proficiency_tier": t_num,
                    "proficiency_label": get_proficiency_label(t_num) if t_num else "",
                    "assigned_students_count": assigned_cnt,
                    "attempts_submitted_count": submitted_cnt,
                    "mode": d.mode,
                    "status": d.status,
                }
            )

        batches = []
        for grp in groups.values():
            grp["tiers"] = [grp["tiers"][k] for k in sorted(grp["tiers"].keys())]
            batches.append(grp)

        return Response(
            {
                "paper_id": paper.id,
                "total_deliveries": len(deliveries),
                "batches": batches,
            },
            status=status.HTTP_200_OK,
        )


def _persist_paper_output_language(paper, raw_lang) -> str | None:
    """Normalize and persist teacher's selected output language in paper.specifications."""
    if not raw_lang or not str(raw_lang).strip():
        return None
    from generation.services.language_service import normalize_language_code

    code = normalize_language_code(raw_lang, default="en")
    specs = dict(paper.specifications or {})
    if specs.get("output_language") != code:
        specs["output_language"] = code
        paper.specifications = specs
        paper.save(update_fields=["specifications", "updated_at"])
    return code


class PaperLanguageReportView(APIView):
    """
    GET /api/papers/{id}/language-report/

    Returns the detected language breakdown & Stage 02 selector options for BOTH
    PDF-backed papers and Curriculum Bank papers (zero LLM calls).
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        paper = get_scoped_papers(request.user).filter(pk=pk).first()
        if not paper:
            return Response({"detail": "Paper not found."}, status=status.HTTP_404_NOT_FOUND)

        from generation.services.language_service import analyze_text_languages

        specs = paper.specifications or {}
        existing_report = specs.get("language_report")
        output_lang = specs.get("output_language")

        if isinstance(existing_report, dict) and existing_report.get("breakdown"):
            return Response(
                {
                    "paper_id": paper.id,
                    "output_language": output_lang or existing_report.get("default_language", "en"),
                    "language_report": existing_report,
                },
                status=status.HTTP_200_OK,
            )

        filename_hint = str(specs.get("pdf_filename") or paper.title or "")
        subject_hint = ", ".join(str(s) for s in (paper.subjects or []) if s)
        sample_text = ""

        if specs.get("source_mode") == "pdf":
            sample_text = str(specs.get("extracted_text") or "").strip()
            if not sample_text and specs.get("inspection_id"):
                try:
                    from papers.services.pdf_harvester import PdfInspectionService

                    cached = PdfInspectionService.get_inspection_data(str(specs["inspection_id"]))
                    if cached:
                        sample_text = str(cached.get("full_text") or "").strip()
                except Exception:
                    pass
        else:
            from content.models import Question

            qs = Question.objects.all()
            chapter_ids = list(specs.get("chapter_ids") or [])
            if paper.chapter_id and paper.chapter_id not in chapter_ids:
                chapter_ids.append(paper.chapter_id)
            if chapter_ids:
                qs = qs.filter(topic__chapter_id__in=chapter_ids)
            elif paper.subjects:
                qs = qs.filter(topic__chapter__book__subject__in=list(paper.subjects))
            texts = list(qs.values_list("question_text", flat=True)[:120])
            sample_text = "\n".join(str(t) for t in texts if t)

        report = analyze_text_languages(
            sample_text,
            filename_hint=filename_hint,
            subject_hint=subject_hint,
        )
        return Response(
            {
                "paper_id": paper.id,
                "output_language": output_lang or report.get("default_language", "en"),
                "language_report": report,
            },
            status=status.HTTP_200_OK,
        )


