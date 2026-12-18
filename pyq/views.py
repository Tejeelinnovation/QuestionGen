"""API views for Past Year Paper (PYQ) stock, trend analysis, and summary notes."""

from __future__ import annotations

import json
import os
import re
from typing import List

from django.db.models import Q
from django.http import HttpResponse
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from content_ingestion.storage.drive_client import GoogleDriveClient
from core.audit import log_action
from papers.models import PaperVersion, VersionStatus
from schools.models import ClassSection
from users.models import CapabilityName
from .models import PastPaperDocument, PyqAnalysisReport, PyqReportStatus, PyqSourceType
from .serializers import (
    PastPaperDocumentDetailSerializer,
    PastPaperDocumentListSerializer,
    PyqAnalysisReportDetailSerializer,
    PyqAnalysisReportListSerializer,
)
from .services import (
    analyze_past_papers,
    build_pyq_notes_docx,
    extract_past_paper_from_bytes,
    extract_past_paper_from_paper_version,
)
from .services.pdf_extractor import IMAGE_EXTENSIONS, PyqExtractionError, merge_image_bytes_to_pdf


def _friendly_upload_error(exc: Exception) -> tuple[str, bool]:
    """Translate backend exceptions into calm, plain-English UI messages + fail-fast flag."""
    if isinstance(exc, PyqExtractionError):
        return exc.user_message, exc.fatal_batch

    raw = str(exc or "").strip()
    low = raw.lower()
    if any(tok in low for tok in ("429", "rate limit", "quota", "too many requests")):
        return (
            "Our AI reader reached its request limit for the moment. Please wait 1–2 minutes and try again.",
            True,
        )
    if any(tok in low for tok in ("503", "502", "504", "500", "unavailable", "overload", "timeout", "timed out")):
        return (
            "Our AI document reader is temporarily busy right now. Processing stopped to avoid long waiting—please try again in a minute.",
            True,
        )
    if "gemini_api_key" in low or "api key" in low:
        return (
            "Automatic document reading is not active right now. Please ask your administrator to check the AI setup.",
            True,
        )
    if any(tok in low for tok in ("password", "encrypted")):
        return (
            "This file is password-protected. Please unlock it first and upload it again.",
            False,
        )
    if any(tok in low for tok in ("cannot open", "damaged", "corrupt", "badzipfile", "eof")):
        return (
            "This file appears damaged or unreadable. Please check the file and try uploading again.",
            False,
        )
    if isinstance(exc, ValueError):
        return raw, False
    return (
        "This file could not be processed cleanly. Please check that it is a clear PDF, Word document, or photo.",
        False,
    )


def _is_super_admin(user) -> bool:
    return bool(user.is_superuser or user.has_capability(CapabilityName.CREATE_SCHOOL))


def _can_view_pyq(user) -> bool:
    if _is_super_admin(user):
        return True
    if not user.school or not getattr(user.school, "pyq_analysis_enabled", False):
        return False
    return bool(
        user.has_capability(CapabilityName.VIEW_PYQ_INSIGHTS)
        or user.has_capability(CapabilityName.MANAGE_PYQ_PAPERS)
    )


def _can_manage_pyq(user) -> bool:
    if _is_super_admin(user):
        return True
    if not user.school or not getattr(user.school, "pyq_analysis_enabled", False):
        return False
    return bool(user.has_capability(CapabilityName.MANAGE_PYQ_PAPERS))


def _infer_year_from_filename(filename: str, fallback_year: int = 2024) -> int:
    m = re.search(r"(20[0-2]\d|199\d)", filename or "")
    if m:
        return int(m.group(1))
    return fallback_year


def _accessible_papers_qs(user):
    qs = PastPaperDocument.objects.select_related("school", "uploaded_by")
    if _is_super_admin(user):
        return qs
    if user.school_id:
        return qs.filter(Q(school_id=user.school_id) | Q(school__isnull=True))
    return qs.filter(school__isnull=True)


def _parse_pyq_level(raw_standard, raw_academic_level=None) -> tuple[int | None, str]:
    """
    Resolve (standard: int | None, academic_level: str) from request payload.
    Supports School ('10', 'Class 10'), College ('B.Tech CSE - Sem 3'),
    Coaching ('JEE', 'NEET', 'GATE'), or custom strings.
    """
    import re
    lvl_str = str(raw_academic_level or "").strip()
    std_str = str(raw_standard).strip() if raw_standard not in (None, "", "null", "None") else ""

    candidate = lvl_str or std_str
    if not candidate:
        return 10, "Class 10"

    m = re.match(r"^(?:class|std\.?|standard|grade)?\s*([1-9]|1[0-2])$", candidate, re.IGNORECASE)
    if m:
        num = int(m.group(1))
        return num, f"Class {num}"

    if candidate.isdigit():
        num = int(candidate)
        return num, f"Class {num}"

    return None, candidate[:120]


def _school_has_level(school_id: int | None, standard: int | None, academic_level: str = "") -> bool:
    """Return True if the school has at least one ClassSection matching `standard` or `academic_level`."""
    if not school_id:
        return False
    if standard is not None and ClassSection.objects.filter(school_id=school_id, standard=standard).exists():
        return True
    lvl = (academic_level or "").strip().lower()
    if lvl:
        for sec in ClassSection.objects.filter(school_id=school_id):
            if sec.academic_level.strip().lower() == lvl or (sec.program and sec.program.strip().lower() == lvl):
                return True
    return False


def _accessible_reports_qs(user):
    qs = PyqAnalysisReport.objects.select_related("school", "created_by")
    if _is_super_admin(user):
        return qs
    if _can_manage_pyq(user):
        return qs.filter(Q(school_id=user.school_id) | Q(school__isnull=True))
    base = qs.filter(
        Q(school_id=user.school_id) | Q(school__isnull=True),
        status=PyqReportStatus.PUBLISHED,
    )
    if getattr(user, "class_section_id", None) and user.class_section:
        sec = user.class_section
        if sec.standard is not None:
            return base.filter(standard=sec.standard)
        lvl_q = Q(academic_level__iexact=sec.academic_level)
        if sec.program:
            lvl_q |= Q(academic_level__iexact=sec.program)
        return base.filter(lvl_q)
    if user.school_id:
        sections = list(ClassSection.objects.filter(school_id=user.school_id))
        institute_standards = [s.standard for s in sections if s.standard is not None]
        institute_levels = [s.academic_level for s in sections if s.academic_level]
        q_filter = Q()
        if institute_standards:
            q_filter |= Q(standard__in=institute_standards)
        for lvl in institute_levels:
            q_filter |= Q(academic_level__iexact=lvl)
        if q_filter:
            return base.filter(q_filter)
    return base.none()


class PastPaperListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _can_view_pyq(request.user):
            return Response(
                {"detail": "PYQ Trend & Summary Notes is not enabled for your account or school."},
                status=status.HTTP_403_FORBIDDEN,
            )

        qs = _accessible_papers_qs(request.user).defer("questions_json").order_by("-created_at", "-exam_year")
        board = request.query_params.get("board")
        standard = request.query_params.get("standard")
        academic_level = request.query_params.get("academic_level")
        subject = request.query_params.get("subject")
        medium = request.query_params.get("medium")
        scope = request.query_params.get("scope")

        if board:
            qs = qs.filter(board__iexact=board.strip())
        if academic_level and academic_level.upper() != "ALL":
            lvl = academic_level.strip()
            parsed_std, _ = _parse_pyq_level(None, lvl)
            if parsed_std is not None:
                qs = qs.filter(Q(standard=parsed_std) | Q(academic_level__iexact=lvl))
            else:
                qs = qs.filter(academic_level__iexact=lvl)
        elif standard:
            try:
                qs = qs.filter(standard=int(standard))
            except ValueError:
                qs = qs.filter(academic_level__iexact=standard.strip())
        if subject:
            qs = qs.filter(subject__icontains=subject.strip())
        if medium:
            qs = qs.filter(medium__iexact=medium.strip())
        if scope == "global":
            qs = qs.filter(school__isnull=True)
        elif scope == "school" and request.user.school_id:
            qs = qs.filter(school_id=request.user.school_id)

        try:
            limit = min(max(int(request.query_params.get("limit") or 1000), 1), 2000)
        except (TypeError, ValueError):
            limit = 1000

        serializer = PastPaperDocumentListSerializer(qs[:limit], many=True)
        return Response(serializer.data)


class PastPaperDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk: int):
        if not _can_view_pyq(request.user):
            return Response({"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN)
        doc = _accessible_papers_qs(request.user).filter(pk=pk).first()
        if not doc:
            return Response({"detail": "Past paper not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(PastPaperDocumentDetailSerializer(doc).data)

    def delete(self, request, pk: int):
        if not _can_manage_pyq(request.user):
            return Response({"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN)
        doc = PastPaperDocument.objects.filter(pk=pk).first()
        if not doc:
            return Response({"detail": "Past paper not found."}, status=status.HTTP_404_NOT_FOUND)
        if not _is_super_admin(request.user) and doc.school_id != request.user.school_id:
            return Response(
                {"detail": "You can only delete papers belonging to your own institution."},
                status=status.HTTP_403_FORBIDDEN,
            )
        title = doc.title
        # Best-effort cleanup of cropped diagrams/tables on Google Drive
        visual_assets = (doc.extraction_metadata or {}).get("visual_assets") or []
        if isinstance(visual_assets, list) and visual_assets:
            try:
                drive_client = GoogleDriveClient()
                if drive_client.is_configured():
                    for asset in visual_assets:
                        fid = (asset or {}).get("drive_file_id")
                        if fid:
                            drive_client.delete_file(str(fid))
            except Exception:
                pass
        log_action(request.user, "pyq.paper_deleted", doc, metadata={"paper_id": pk, "title": title})
        doc.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class PastPaperVisualDeleteView(APIView):
    """Remove an unwanted extracted visual from a paper, Google Drive, and linked reports."""

    permission_classes = [IsAuthenticated]

    def delete(self, request, pk: int, asset_id: str):
        if not _can_manage_pyq(request.user):
            return Response({"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN)
        doc = PastPaperDocument.objects.filter(pk=pk).first()
        if not doc:
            return Response({"detail": "Past paper not found."}, status=status.HTTP_404_NOT_FOUND)
        if not _is_super_admin(request.user) and doc.school_id != request.user.school_id:
            return Response(
                {"detail": "You can only edit papers belonging to your own institution."},
                status=status.HTTP_403_FORBIDDEN,
            )

        meta = dict(doc.extraction_metadata or {})
        raw_assets = list(meta.get("visual_assets") or [])
        target_asset = next(
            (a for a in raw_assets if isinstance(a, dict) and str(a.get("asset_id")) == str(asset_id)),
            None,
        )
        if not target_asset:
            return Response({"detail": "Visual asset not found on this paper."}, status=status.HTTP_404_NOT_FOUND)

        remaining_assets = [
            a for a in raw_assets if not (isinstance(a, dict) and str(a.get("asset_id")) == str(asset_id))
        ]
        meta["visual_assets"] = remaining_assets
        meta["visual_count"] = len(remaining_assets)
        doc.extraction_metadata = meta

        # Unlink from paper questions
        updated_qs = []
        for q in (doc.questions_json or []):
            if isinstance(q, dict) and q.get("visual_refs"):
                q_copy = dict(q)
                q_copy["visual_refs"] = [r for r in q_copy["visual_refs"] if str(r) != str(asset_id)]
                updated_qs.append(q_copy)
            else:
                updated_qs.append(q)
        doc.questions_json = updated_qs
        doc.save(update_fields=["extraction_metadata", "questions_json", "updated_at"])

        # Remove from Google Drive (best-effort)
        fid = str(target_asset.get("drive_file_id") or "").strip()
        if fid:
            try:
                drive_client = GoogleDriveClient()
                if drive_client.is_configured():
                    drive_client.delete_file(fid)
            except Exception:
                pass

        # Clean deleted visual URL from linked reports so Print/PDF & Word stay synced
        removed_url = str(target_asset.get("url") or "").strip()
        if removed_url:
            report_qs = PyqAnalysisReport.objects.filter(school_id=doc.school_id)
            for rep in report_qs:
                if doc.id not in (rep.paper_ids or []):
                    continue
                changed = False
                notes_list = []
                for note in (rep.summary_notes_json or []):
                    if isinstance(note, dict) and isinstance(note.get("visual_aids"), list):
                        filtered = [v for v in note["visual_aids"] if str((v or {}).get("url") or "") != removed_url]
                        if len(filtered) != len(note["visual_aids"]):
                            changed = True
                            n_copy = dict(note)
                            n_copy["visual_aids"] = filtered
                            notes_list.append(n_copy)
                            continue
                    notes_list.append(note)

                clusters_list = []
                for cl in (rep.repeated_clusters_json or []):
                    if isinstance(cl, dict) and isinstance(cl.get("occurrences"), list):
                        new_occs = []
                        cl_changed = False
                        for occ in cl["occurrences"]:
                            if isinstance(occ, dict) and isinstance(occ.get("visual_urls"), list):
                                filt_urls = [u for u in occ["visual_urls"] if str(u) != removed_url]
                                if len(filt_urls) != len(occ["visual_urls"]):
                                    cl_changed = True
                                    occ_copy = dict(occ)
                                    occ_copy["visual_urls"] = filt_urls
                                    new_occs.append(occ_copy)
                                    continue
                            new_occs.append(occ)
                        if cl_changed:
                            changed = True
                            cl_copy = dict(cl)
                            cl_copy["occurrences"] = new_occs
                            clusters_list.append(cl_copy)
                            continue
                    clusters_list.append(cl)

                if changed:
                    rep.summary_notes_json = notes_list
                    rep.repeated_clusters_json = clusters_list
                    rep.save(update_fields=["summary_notes_json", "repeated_clusters_json", "updated_at"])

        log_action(request.user, "pyq.visual_deleted", doc, metadata={"asset_id": asset_id})
        return Response(PastPaperDocumentDetailSerializer(doc).data)


class PastPaperBatchUploadView(APIView):
    """
    Upload 1–10 past-year PDF/DOCX/TXT papers, extract structured questions JSON
    in PostgreSQL, and immediately discard the raw uploaded binary (zero file storage).
    """

    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        if not _can_manage_pyq(request.user):
            return Response(
                {"detail": "You do not have permission to upload past year papers."},
                status=status.HTTP_403_FORBIDDEN,
            )

        uploaded_files = request.FILES.getlist("files")
        if not uploaded_files and "file" in request.FILES:
            uploaded_files = [request.FILES["file"]]
        if not uploaded_files:
            return Response(
                {"detail": "Please attach at least one PDF, DOCX, TXT, or JPG/PNG/WEBP image question paper."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(uploaded_files) > 10:
            return Response(
                {"detail": "Upload up to 10 papers per batch to keep extraction fast."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        board = (request.data.get("board") or "CBSE").strip()
        subject = (request.data.get("subject") or "").strip()
        medium = (request.data.get("medium") or "English").strip()
        exam_session = (request.data.get("exam_session") or "").strip()
        if not subject:
            return Response(
                {"detail": "Subject is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        standard, academic_level = _parse_pyq_level(
            request.data.get("standard"),
            request.data.get("academic_level"),
        )

        # Optional per-file year overrides (JSON array or comma-separated)
        raw_years = request.data.get("years")
        parsed_years: List[int] = []
        if raw_years:
            try:
                loaded = json.loads(raw_years) if isinstance(raw_years, str) else raw_years
                if isinstance(loaded, list):
                    parsed_years = [int(y) for y in loaded]
            except Exception:
                pass

        default_year = int(request.data.get("exam_year") or 2024)
        is_global_req = str(request.data.get("is_global") or "").lower() in {"1", "true", "yes"}
        if is_global_req and _is_super_admin(request.user):
            target_school = None
            source_type = PyqSourceType.GLOBAL_SEED
        else:
            target_school = request.user.school
            source_type = PyqSourceType.SCHOOL_UPLOAD

        created_docs: List[PastPaperDocument] = []
        skipped_duplicates: List[str] = []
        errors: List[dict] = []
        skipped_remaining: List[str] = []
        halt_reason: str = ""
        aborted_early = False
        existing_hashes = set(
            PastPaperDocument.objects.filter(school=target_school)
            .exclude(content_hash="")
            .values_list("content_hash", flat=True)
        )

        # Optionally merge multiple uploaded mobile camera photos into 1 multi-page PDF paper
        combine_images = str(request.data.get("combine_images") or "").lower() in {"1", "true", "yes"}
        if combine_images and len(uploaded_files) > 1:
            all_imgs = all(
                os.path.splitext(f.name or "")[1].lower() in IMAGE_EXTENSIONS
                for f in uploaded_files
            )
            if all_imgs:
                total_sz = sum(f.size or 0 for f in uploaded_files)
                if total_sz > 25 * 1024 * 1024:
                    return Response(
                        {"detail": "The selected photos together exceed the 25 MB upload limit. Please upload fewer photos at once."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                try:
                    img_items = [(f.name or f"page_{i+1}.jpg", f.read()) for i, f in enumerate(uploaded_files)]
                    merged_bytes = merge_image_bytes_to_pdf(img_items)
                    from django.core.files.uploadedfile import SimpleUploadedFile

                    first_yr = (
                        parsed_years[0]
                        if parsed_years
                        else _infer_year_from_filename(uploaded_files[0].name or "", fallback_year=default_year)
                    )
                    parsed_years = [first_yr]
                    uploaded_files = [
                        SimpleUploadedFile(
                            f"{subject.replace(' ', '_')}_{first_yr}_photos.pdf",
                            merged_bytes,
                            content_type="application/pdf",
                        )
                    ]
                except Exception:
                    return Response(
                        {"detail": "We could not combine those photos into one paper. Please check that all files are valid JPG, PNG, or WEBP images."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

        for idx, f_obj in enumerate(uploaded_files):
            fname = f_obj.name or f"paper_{idx + 1}.pdf"
            if f_obj.size and f_obj.size > 25 * 1024 * 1024:
                errors.append({"filename": fname, "error": "This file is larger than 25 MB. Please compress or split it into smaller files."})
                continue

            exam_year = (
                parsed_years[idx]
                if idx < len(parsed_years)
                else _infer_year_from_filename(fname, fallback_year=default_year)
            )

            try:
                file_bytes = f_obj.read()
                extracted = extract_past_paper_from_bytes(
                    file_bytes,
                    fname,
                    board=board,
                    standard=standard if standard is not None else academic_level,
                    subject=subject,
                    medium=medium,
                    exam_year=exam_year,
                    existing_hashes=existing_hashes,
                )
            except Exception as exc:
                friendly_msg, is_fatal = _friendly_upload_error(exc)
                errors.append({"filename": fname, "error": friendly_msg})
                if is_fatal:
                    aborted_early = True
                    halt_reason = friendly_msg
                    skipped_remaining = [
                        (rem.name or f"paper_{r_idx + 1}.pdf")
                        for r_idx, rem in enumerate(uploaded_files[idx + 1 :], start=idx + 1)
                    ]
                    break
                continue

            if extracted.get("duplicate"):
                skipped_duplicates.append(fname)
                continue

            c_hash = extracted.get("content_hash") or ""
            if c_hash:
                if c_hash in existing_hashes or PastPaperDocument.objects.filter(
                    school=target_school,
                    content_hash=c_hash,
                ).exists():
                    skipped_duplicates.append(fname)
                    continue
                existing_hashes.add(c_hash)

            clean_base = os.path.splitext(os.path.basename(fname))[0].replace("_", " ").strip()
            title = f"{board} {academic_level} {subject} ({exam_year})"
            if clean_base and str(exam_year) not in clean_base:
                title = f"{title} — {clean_base[:60]}"

            doc = PastPaperDocument.objects.create(
                school=target_school,
                uploaded_by=request.user,
                source_type=source_type,
                title=title[:255],
                board=board,
                standard=standard,
                academic_level=academic_level,
                subject=subject,
                medium=medium,
                exam_year=exam_year,
                exam_session=exam_session,
                content_hash=c_hash,
                questions_json=extracted["questions"],
                question_count=extracted["question_count"],
                total_marks=extracted["total_marks"],
                extraction_metadata=extracted["extraction_metadata"],
            )
            created_docs.append(doc)

        if created_docs:
            log_action(
                request.user,
                "pyq.papers_uploaded",
                created_docs[0],
                metadata={
                    "count": len(created_docs),
                    "board": board,
                    "standard": standard,
                    "academic_level": academic_level,
                    "subject": subject,
                    "is_global": target_school is None,
                },
            )

        if aborted_early and not created_docs:
            return Response(
                {
                    "detail": halt_reason,
                    "created_count": 0,
                    "skipped_duplicates": skipped_duplicates,
                    "errors": errors,
                    "aborted_early": True,
                    "halt_reason": halt_reason,
                    "skipped_remaining": skipped_remaining,
                    "papers": [],
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        return Response(
            {
                "created_count": len(created_docs),
                "skipped_duplicates": skipped_duplicates,
                "errors": errors,
                "aborted_early": aborted_early,
                "halt_reason": halt_reason,
                "skipped_remaining": skipped_remaining,
                "papers": PastPaperDocumentListSerializer(created_docs, many=True).data,
            },
            status=status.HTTP_201_CREATED if created_docs else status.HTTP_200_OK,
        )


class PastPaperImportVersionView(APIView):
    """Import an existing finalized platform PaperVersion into PYQ JSON stock."""

    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser]

    def post(self, request):
        if not _can_manage_pyq(request.user):
            return Response({"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN)

        version_id = request.data.get("paper_version_id")
        if not version_id:
            return Response({"detail": "paper_version_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        pv = PaperVersion.objects.select_related("paper", "paper__school", "paper__chapter__book").filter(
            pk=version_id, status=VersionStatus.FINALIZED
        ).first()
        if not pv:
            return Response({"detail": "Finalized PaperVersion not found."}, status=status.HTTP_404_NOT_FOUND)

        if not _is_super_admin(request.user) and pv.paper.school_id != request.user.school_id:
            return Response({"detail": "Cross-school import is not permitted."}, status=status.HTTP_403_FORBIDDEN)

        extracted = extract_past_paper_from_paper_version(pv)
        book = pv.paper.chapter.book if pv.paper.chapter_id else None
        board = (request.data.get("board") or (book.board if book else "") or "CBSE").strip()
        standard, academic_level = _parse_pyq_level(
            request.data.get("standard"),
            request.data.get("academic_level") or (book.grade if book else ""),
        )
        subject = (
            request.data.get("subject")
            or (pv.paper.subjects[0] if pv.paper.subjects else "")
            or (book.subject if book else "")
            or "General"
        ).strip()
        medium = (request.data.get("medium") or "English").strip()
        exam_year = int(request.data.get("exam_year") or pv.created_at.year)

        doc = PastPaperDocument.objects.create(
            school=pv.paper.school if not _is_super_admin(request.user) else pv.paper.school,
            uploaded_by=request.user,
            source_type=PyqSourceType.INTERNAL_PAPER,
            source_paper_version=pv,
            title=f"{pv.paper.title} (v{pv.version_label})",
            board=board,
            standard=standard,
            academic_level=academic_level,
            subject=subject,
            medium=medium,
            exam_year=exam_year,
            content_hash=extracted["content_hash"],
            questions_json=extracted["questions"],
            question_count=extracted["question_count"],
            total_marks=extracted["total_marks"],
            extraction_metadata=extracted["extraction_metadata"],
        )
        log_action(request.user, "pyq.version_imported", doc, metadata={"version_id": pv.id})
        return Response(PastPaperDocumentListSerializer(doc).data, status=status.HTTP_201_CREATED)


class PyqReportListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _can_view_pyq(request.user):
            return Response(
                {"detail": "PYQ Trend & Summary Notes is not enabled for your account or school."},
                status=status.HTTP_403_FORBIDDEN,
            )

        qs = _accessible_reports_qs(request.user)
        board = request.query_params.get("board")
        standard = request.query_params.get("standard")
        academic_level = request.query_params.get("academic_level")
        subject = request.query_params.get("subject")
        if board:
            qs = qs.filter(board__iexact=board.strip())
        if academic_level and academic_level.upper() != "ALL":
            lvl = academic_level.strip()
            parsed_std, _ = _parse_pyq_level(None, lvl)
            if parsed_std is not None:
                qs = qs.filter(Q(standard=parsed_std) | Q(academic_level__iexact=lvl))
            else:
                qs = qs.filter(academic_level__iexact=lvl)
        elif standard:
            try:
                qs = qs.filter(standard=int(standard))
            except ValueError:
                qs = qs.filter(academic_level__iexact=standard.strip())
        if subject:
            qs = qs.filter(subject__icontains=subject.strip())

        return Response(
            PyqAnalysisReportListSerializer(qs[:100], many=True, context={"request": request}).data
        )


class PyqReportAnalyzeView(APIView):
    """
    Analyze matching past papers (Global Stock, School Stock, or Combined),
    calculate repeat-frequency stats, enrich with matching ingested textbooks,
    and persist high-yield Summary Notes.
    """

    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser]

    def post(self, request):
        if not _can_manage_pyq(request.user):
            return Response(
                {"detail": "You do not have permission to run PYQ trend analysis."},
                status=status.HTTP_403_FORBIDDEN,
            )

        board = (request.data.get("board") or "CBSE").strip()
        subject = (request.data.get("subject") or "").strip()
        medium = (request.data.get("medium") or "English").strip()
        standard, academic_level = _parse_pyq_level(
            request.data.get("standard"),
            request.data.get("academic_level"),
        )

        if not subject:
            return Response({"detail": "Subject is required for analysis."}, status=status.HTTP_400_BAD_REQUEST)

        include_global = bool(request.data.get("include_global_stock", True))
        enrich_textbook = bool(request.data.get("enrich_with_textbook", True))
        paper_ids = request.data.get("paper_ids")

        qs = _accessible_papers_qs(request.user)
        if isinstance(paper_ids, list) and paper_ids:
            qs = qs.filter(id__in=paper_ids)
        else:
            qs = qs.filter(
                board__iexact=board,
                subject__icontains=subject,
                medium__iexact=medium,
            )
            if standard is not None:
                qs = qs.filter(Q(standard=standard) | Q(academic_level__iexact=academic_level))
            else:
                qs = qs.filter(academic_level__iexact=academic_level)
            if not include_global and request.user.school_id:
                qs = qs.filter(school_id=request.user.school_id)

        papers = list(qs.order_by("-exam_year"))
        if not papers:
            return Response(
                {
                    "detail": (
                        f"No past papers found for {board} {academic_level} {subject} ({medium}). "
                        "Upload past papers first or include Global Board Stock."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        is_global_report = bool(
            _is_super_admin(request.user) and request.data.get("is_global", False)
        )
        target_school = None if is_global_report else request.user.school

        try:
            analysis = analyze_past_papers(
                papers,
                board=board,
                standard=standard if standard is not None else academic_level,
                academic_level=academic_level,
                subject=subject,
                medium=medium,
                school_id=target_school.id if target_school else None,
                enrich_with_textbook=enrich_textbook,
            )
        except Exception as exc:
            friendly_msg, _ = _friendly_upload_error(exc)
            return Response(
                {"detail": friendly_msg},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        req_status = str(request.data.get("status") or PyqReportStatus.PUBLISHED).upper()
        if req_status not in {PyqReportStatus.DRAFT, PyqReportStatus.PUBLISHED}:
            req_status = PyqReportStatus.PUBLISHED
        if req_status == PyqReportStatus.PUBLISHED and not _is_super_admin(request.user):
            if not _school_has_level(target_school.id if target_school else None, standard, academic_level):
                req_status = PyqReportStatus.DRAFT

        years_lbl = (
            f"{analysis['years_covered'][0]}–{analysis['years_covered'][-1]}"
            if len(analysis["years_covered"]) > 1
            else (str(analysis["years_covered"][0]) if analysis["years_covered"] else "PYQ")
        )
        title = (
            request.data.get("title") or f"{board} {academic_level} {subject} ({years_lbl}) Revision Notes"
        ).strip()

        report = PyqAnalysisReport.objects.create(
            school=target_school,
            created_by=request.user,
            title=title[:255],
            board=board,
            standard=standard,
            academic_level=academic_level,
            subject=subject,
            medium=medium,
            include_global_stock=include_global,
            textbook_enriched=analysis["textbook_enriched"],
            matched_textbook_titles=analysis["matched_textbook_titles"],
            paper_ids=analysis["paper_ids"],
            years_covered=analysis["years_covered"],
            papers_analyzed_count=analysis["papers_analyzed_count"],
            total_questions_analyzed=analysis["total_questions_analyzed"],
            topic_stats_json=analysis["topic_stats"],
            repeated_clusters_json=analysis["repeated_clusters"],
            summary_notes_json=analysis["summary_notes"],
            status=req_status,
        )

        log_action(
            request.user,
            "pyq.report_generated",
            report,
            metadata={
                "papers_count": report.papers_analyzed_count,
                "questions_count": report.total_questions_analyzed,
                "textbook_enriched": report.textbook_enriched,
            },
        )
        return Response(
            PyqAnalysisReportDetailSerializer(report, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )


class PyqReportDetailView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser]

    def get(self, request, pk: int):
        if not _can_view_pyq(request.user):
            return Response({"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN)
        report = _accessible_reports_qs(request.user).filter(pk=pk).first()
        if not report:
            return Response({"detail": "PYQ report not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(PyqAnalysisReportDetailSerializer(report, context={"request": request}).data)

    def patch(self, request, pk: int):
        if not _can_manage_pyq(request.user):
            return Response({"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN)
        report = PyqAnalysisReport.objects.filter(pk=pk).first()
        if not report:
            return Response({"detail": "PYQ report not found."}, status=status.HTTP_404_NOT_FOUND)
        if not _is_super_admin(request.user) and report.school_id != request.user.school_id:
            return Response(
                {"detail": "You can only edit reports belonging to your own institution."},
                status=status.HTTP_403_FORBIDDEN,
            )

        updated_fields: List[str] = []
        if "title" in request.data and str(request.data["title"]).strip():
            report.title = str(request.data["title"]).strip()[:255]
            updated_fields.append("title")
        if "status" in request.data:
            new_st = str(request.data["status"]).upper().strip()
            if new_st in {PyqReportStatus.DRAFT, PyqReportStatus.PUBLISHED}:
                if (
                    new_st == PyqReportStatus.PUBLISHED
                    and not _is_super_admin(request.user)
                    and not _school_has_level(report.school_id, report.standard, report.academic_level)
                ):
                    lvl_label = report.academic_level_display
                    return Response(
                        {
                            "detail": (
                                f"Cannot publish to students: {lvl_label} is not added to your institute yet. "
                                f"Ask your School Admin to add {lvl_label} before publishing."
                            )
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                report.status = new_st
                updated_fields.append("status")
        if "summary_notes_json" in request.data and isinstance(request.data["summary_notes_json"], list):
            report.summary_notes_json = request.data["summary_notes_json"]
            updated_fields.append("summary_notes_json")

        if updated_fields:
            report.save(update_fields=updated_fields + ["updated_at"])
            log_action(request.user, "pyq.report_updated", report, metadata={"fields": updated_fields})

        return Response(PyqAnalysisReportDetailSerializer(report, context={"request": request}).data)

    def delete(self, request, pk: int):
        if not _can_manage_pyq(request.user):
            return Response({"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN)
        report = PyqAnalysisReport.objects.filter(pk=pk).first()
        if not report:
            return Response({"detail": "PYQ report not found."}, status=status.HTTP_404_NOT_FOUND)
        if not _is_super_admin(request.user) and report.school_id != request.user.school_id:
            return Response({"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN)
        log_action(request.user, "pyq.report_deleted", report, metadata={"report_id": pk})
        report.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class PyqReportDocxExportView(APIView):
    """Download A4 Word (.docx) Revision Summary Notes for a PYQ report."""

    permission_classes = [IsAuthenticated]

    def get(self, request, pk: int):
        if not _can_view_pyq(request.user):
            return Response({"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN)
        report = _accessible_reports_qs(request.user).filter(pk=pk).first()
        if not report:
            return Response({"detail": "PYQ report not found."}, status=status.HTTP_404_NOT_FOUND)

        docx_bytes = build_pyq_notes_docx(report)
        safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", report.title or "PYQ_Notes").strip("_")
        filename = f"{safe_name}_Summary_Notes.docx"
        response = HttpResponse(
            docx_bytes,
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response["X-Filename"] = filename
        return response
