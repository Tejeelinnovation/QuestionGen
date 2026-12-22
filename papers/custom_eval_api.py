"""
Custom Evaluation Paper Builder APIs (Phase 2).

Supports:
  1. Smart diagram/visual image upload to Google Drive (with local dev fallback)
     via POST /api/papers/custom-diagram-upload/
  2. Browsing & mixing questions across ALL proficiency tiers (1..10) from both
     the Question Bank and existing school PaperVersions
     via GET /api/papers/all-tier-questions/
  3. Creating a customized evaluation Paper (+ PaperVersion + optional Delivery +
     optional TierRequest attachment) containing mixed all-tier questions AND
     teacher-authored questions of ANY format, ANY marks, and visual/diagram attachments,
     optionally also saving teacher-authored questions to the Question Bank
     via POST /api/papers/custom-evaluation-paper/
"""

from __future__ import annotations

import os
import re
import uuid
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from rest_framework import serializers, status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from content.models import (
    BankSource,
    Book,
    Chapter,
    Difficulty,
    LearnerLevel,
    Question,
    QuestionType,
    Topic,
    ValidationStatus,
)
from content_ingestion.storage.drive_client import GoogleDriveClient
from core.audit import log_action
from core.models import NotificationCategory
from core.notifications import notify_user
from papers.models import (
    Delivery,
    DeliveryMode,
    DeliveryStatus,
    Paper,
    PaperStatus,
    PaperVersion,
    VersionStatus,
)
from users.models import (
    CapabilityName,
    TierRequest,
    TierRequestStatus,
    User,
)
from users.tier_routing import normalize_subject_key
from users.tiers import get_proficiency_label

ALLOWED_IMAGE_TYPES = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/webp": "webp",
    "image/svg+xml": "svg",
}
MAX_DIAGRAM_BYTES = 10 * 1024 * 1024  # 10 MB

# Map free-form custom formats onto content.QuestionType when saving to DB
_BANK_QUESTION_TYPE_MAP = {
    "MCQ": QuestionType.MCQ,
    "MSQ": QuestionType.MSQ,
    "TRUE_FALSE": QuestionType.MCQ,
    "ONE_WORD": QuestionType.ONE_WORD,
    "FILL_IN_THE_BLANKS": QuestionType.FILL_IN_THE_BLANKS,
    "FILL_BLANK": QuestionType.FILL_IN_THE_BLANKS,
    "MATCH_THE_FOLLOWING": QuestionType.MATCH_THE_FOLLOWING,
    "MATCH": QuestionType.MATCH_THE_FOLLOWING,
    "DIAGRAM_BASED": QuestionType.DIAGRAM_BASED,
    "DIAGRAM_LABEL": QuestionType.DIAGRAM_BASED,
    "COMPREHENSION_BASED": QuestionType.COMPREHENSION_BASED,
    "CASE_STUDY": QuestionType.COMPREHENSION_BASED,
    "NUMERICAL": QuestionType.SHORT_ANSWER,
    "ASSERTION_REASON": QuestionType.MCQ,
    "SHORT_ANSWER": QuestionType.SHORT_ANSWER,
    "LONG_ANSWER": QuestionType.LONG_ANSWER,
}


def _slug_part(raw: str, fallback: str = "general") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (raw or "").strip()).strip("_")
    return cleaned[:48] or fallback


def _is_teacher_or_admin(user: User) -> bool:
    return (
        user.is_superuser
        or user.has_capability(CapabilityName.CREATE_SCHOOL)
        or user.has_capability(CapabilityName.CREATE_SCHOOL_ADMIN)
        or user.has_capability(CapabilityName.VIEW_SCHOOL_WIDE_CONTROLS)
        or user.has_capability(CapabilityName.CREATE_PAPER)
        or user.has_capability(CapabilityName.ASSIGN_TEST)
    )


def _resolve_or_create_topic(
    *,
    topic_id: int | None,
    subject: str,
    chapter: Chapter | None,
) -> Topic | None:
    if topic_id:
        topic = Topic.objects.filter(pk=topic_id).first()
        if topic:
            return topic
    if chapter is not None:
        existing = chapter.topics.order_by("id").first()
        if existing:
            return existing
        return Topic.objects.create(chapter=chapter, name="Teacher Custom Questions")
    if subject:
        book = Book.objects.filter(subject__iexact=subject.strip()).order_by("id").first()
        if book is None:
            book = Book.objects.create(
                title=f"{subject.strip()} Custom Bank",
                board="Custom",
                subject=subject.strip(),
                grade="All",
            )
        ch = book.chapters.order_by("chapter_order").first()
        if ch is None:
            ch = Chapter.objects.create(book=book, title="Teacher Custom Questions", chapter_order=1)
        tp = ch.topics.order_by("id").first()
        if tp is None:
            tp = Topic.objects.create(chapter=ch, name="General")
        return tp
    return None


# ---------------------------------------------------------------------------
# 1. Smart Diagram / Visual Image Upload (Google Drive + Local Fallback)
# ---------------------------------------------------------------------------

class CustomDiagramUploadView(APIView):
    """
    POST /api/papers/custom-diagram-upload/
    Accepts multipart/form-data with:
      - file: image (PNG, JPG, WebP, SVG; max 10 MB)
      - subject: optional subject label for smart Drive folder grouping
    """

    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        caller = request.user
        if not _is_teacher_or_admin(caller):
            return Response(
                {"detail": "Only teachers and admins can upload custom exam diagrams."},
                status=status.HTTP_403_FORBIDDEN,
            )

        upload = request.FILES.get("file") or request.FILES.get("image")
        if not upload:
            return Response({"detail": "Please attach an image file under 'file'."}, status=status.HTTP_400_BAD_REQUEST)

        content_type = (upload.content_type or "").lower().strip()
        if content_type not in ALLOWED_IMAGE_TYPES:
            return Response(
                {"detail": f"Unsupported image format '{content_type}'. Allowed: PNG, JPG, WebP, SVG."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if upload.size > MAX_DIAGRAM_BYTES:
            return Response(
                {"detail": "Image file exceeds the 10 MB maximum size."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ext = ALLOWED_IMAGE_TYPES[content_type]
        raw_bytes = upload.read()
        figure_id = f"custom_diag_{uuid.uuid4().hex[:16]}"
        subject = (request.data.get("subject") or "General").strip()
        school_slug = _slug_part(getattr(caller.school, "name", "global"), "global")
        subject_slug = _slug_part(subject, "general")
        dest_name = f"{figure_id}.{ext}"

        drive = GoogleDriveClient()
        storage_mode = "local"
        drive_file_id = ""
        web_view_link = ""

        if drive.is_configured():
            result = drive.upload_bytes(
                data=raw_bytes,
                destination_name=dest_name,
                mime_type=content_type,
                folder_path=["custom_eval_diagrams", school_slug, subject_slug],
            )
            drive_file_id = result.get("file_id", "") or ""
            web_view_link = result.get("web_view_link", "") or ""
            if drive_file_id and not drive_file_id.startswith("local_"):
                storage_mode = "google_drive"

        # Save local disk copy when Drive is unavailable or local storage is enabled
        store_local = getattr(settings, "STORE_DIAGRAMS_LOCAL", settings.DEBUG)
        image_url = f"/api/papers/diagram-asset/{figure_id}/"
        if storage_mode == "local" or store_local:
            diag_dir = os.path.join(settings.MEDIA_ROOT, "diagrams")
            os.makedirs(diag_dir, exist_ok=True)
            disk_path = os.path.join(diag_dir, f"{figure_id}.png" if ext == "png" else f"{figure_id}.{ext}")
            with open(disk_path, "wb") as f:
                f.write(raw_bytes)
            if ext != "png" and storage_mode == "local":
                image_url = f"{settings.MEDIA_URL}diagrams/{figure_id}.{ext}"

        log_action(
            user=caller,
            action="paper.custom_diagram_uploaded",
            target=caller.school or caller,
            metadata={
                "figure_id": figure_id,
                "storage": storage_mode,
                "drive_file_id": drive_file_id,
                "subject": subject,
                "size_bytes": len(raw_bytes),
            },
        )
        return Response(
            {
                "figure_id": figure_id,
                "drive_file_id": drive_file_id,
                "web_view_link": web_view_link,
                "image_url": image_url,
                "mime_type": content_type,
                "file_name": dest_name,
                "storage": storage_mode,
            },
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------------------------
# 2. All-Tier Question Browser (Bank + Existing PaperVersions Across Tiers 1..10)
# ---------------------------------------------------------------------------

class AllTierQuestionsView(APIView):
    """
    GET /api/papers/all-tier-questions/
    Query params:
      - subject: filter by subject (alias-aware)
      - tier: filter by numeric tier 1..10 (omit to browse ALL tiers)
      - question_type: optional filter
      - difficulty: EASY | MEDIUM | HARD
      - search: substring search in question_text
      - limit: max items (default 100, max 300)
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        caller = request.user
        if not _is_teacher_or_admin(caller):
            return Response(
                {"detail": "Only teachers and admins can browse all-tier question pools."},
                status=status.HTTP_403_FORBIDDEN,
            )

        subject_filter = (request.query_params.get("subject") or "").strip()
        subject_key = normalize_subject_key(subject_filter)
        tier_param = (request.query_params.get("tier") or "").strip()
        target_tier = int(tier_param) if tier_param.isdigit() else None
        qtype_filter = (request.query_params.get("question_type") or "").strip().upper()
        diff_filter = (request.query_params.get("difficulty") or "").strip().upper()
        search_q = (request.query_params.get("search") or "").strip().lower()
        try:
            limit = max(1, min(300, int(request.query_params.get("limit") or 100)))
        except (TypeError, ValueError):
            limit = 100

        results: list[dict[str, Any]] = []
        seen_texts: set[str] = set()

        # A. Question Bank (content.Question)
        bank_qs = Question.objects.filter(is_active=True).select_related("topic__chapter__book")
        if caller.school_id is not None:
            bank_qs = bank_qs.filter(Q(school_id=caller.school_id) | Q(bank_source=BankSource.GLOBAL))
            if getattr(caller.school, "validation_workflow_enabled", False):
                bank_qs = bank_qs.filter(validation_status=ValidationStatus.APPROVED)
        if qtype_filter:
            bank_qs = bank_qs.filter(question_type=qtype_filter)
        if diff_filter:
            bank_qs = bank_qs.filter(difficulty=diff_filter)

        for q in bank_qs[:300]:
            q_subj = q.topic.chapter.book.subject if q.topic_id else ""
            if subject_key and normalize_subject_key(q_subj) != subject_key:
                continue
            if search_q and search_q not in (q.question_text or "").lower():
                continue
            dedup_key = re.sub(r"\s+", " ", (q.question_text or "").strip().lower())
            if not dedup_key or dedup_key in seen_texts:
                continue
            # Infer rough display tier for bank questions if not tagged
            inferred_tier = {"EASY": 2, "MEDIUM": 5, "HARD": 8}.get(q.difficulty, 5)
            if target_tier is not None and inferred_tier != target_tier:
                continue
            seen_texts.add(dedup_key)
            results.append(
                {
                    "source": "BANK",
                    "question_id": q.id,
                    "question_text": q.question_text,
                    "question_type": q.question_type,
                    "marks": float(q.marks),
                    "difficulty": q.difficulty,
                    "learner_level": q.learner_level,
                    "proficiency_tier": inferred_tier,
                    "tier_label": get_proficiency_label(inferred_tier),
                    "options": q.options,
                    "correct_answer": q.correct_answer,
                    "explanation": q.explanation,
                    "subject": q_subj,
                    "topic_name": q.topic.name if q.topic_id else "",
                    "figure_id": None,
                    "diagram_url": None,
                }
            )
            if len(results) >= limit:
                return Response({"questions": results, "count": len(results)}, status=status.HTTP_200_OK)

        # B. Existing PaperVersion Snapshots across ALL tiers (1..10)
        ver_qs = PaperVersion.objects.select_related("paper", "paper__chapter__book").order_by("-created_at")
        if caller.school_id is not None:
            ver_qs = ver_qs.filter(paper__school_id=caller.school_id)
        if target_tier is not None:
            ver_qs = ver_qs.filter(proficiency_tier=target_tier)

        for ver in ver_qs[:80]:
            p_subjects = ver.paper.subjects or []
            p_subj = ""
            if p_subjects:
                first = p_subjects[0]
                p_subj = (first.get("name") if isinstance(first, dict) else str(first)) or ""
            elif ver.paper.chapter_id and ver.paper.chapter.book_id:
                p_subj = ver.paper.chapter.book.subject or ""
            if subject_key and normalize_subject_key(p_subj) != subject_key:
                continue

            v_tier = ver.proficiency_tier
            for item in ver.question_snapshot or []:
                if not isinstance(item, dict):
                    continue
                q_text = (item.get("question_text") or "").strip()
                if not q_text:
                    continue
                dedup_key = re.sub(r"\s+", " ", q_text.lower())
                if dedup_key in seen_texts:
                    continue
                it_type = (item.get("question_type") or "SHORT_ANSWER").upper()
                if qtype_filter and it_type != qtype_filter:
                    continue
                it_diff = (item.get("difficulty") or "MEDIUM").upper()
                if diff_filter and it_diff != diff_filter:
                    continue
                if search_q and search_q not in q_text.lower():
                    continue
                seen_texts.add(dedup_key)
                results.append(
                    {
                        "source": "PAPER_VERSION",
                        "paper_version_id": ver.id,
                        "question_id": item.get("id") or item.get("question_id"),
                        "question_text": q_text,
                        "question_type": it_type,
                        "marks": float(item.get("marks") or 1),
                        "difficulty": it_diff,
                        "learner_level": item.get("learner_level") or "INTERMEDIATE",
                        "proficiency_tier": item.get("proficiency_tier") or v_tier,
                        "tier_label": get_proficiency_label(item.get("proficiency_tier") or v_tier)
                        if (item.get("proficiency_tier") or v_tier)
                        else None,
                        "options": item.get("options"),
                        "correct_answer": item.get("correct_answer") or "",
                        "explanation": item.get("explanation") or "",
                        "subject": p_subj,
                        "topic_name": item.get("topic_name") or item.get("section") or "",
                        "figure_id": item.get("figure_id"),
                        "diagram_url": item.get("diagram_url") or item.get("image_url"),
                    }
                )
                if len(results) >= limit:
                    break
            if len(results) >= limit:
                break

        return Response({"questions": results, "count": len(results)}, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# 3. Custom Evaluation Paper Creation (All Tiers + Own Questions + Visuals)
# ---------------------------------------------------------------------------

class CustomQuestionItemSerializer(serializers.Serializer):
    question_text = serializers.CharField(min_length=1)
    question_type = serializers.CharField(max_length=60, default="SHORT_ANSWER")
    marks = serializers.DecimalField(max_digits=6, decimal_places=2, min_value=Decimal("0.25"))
    difficulty = serializers.ChoiceField(
        choices=[Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD],
        default=Difficulty.MEDIUM,
    )
    learner_level = serializers.ChoiceField(
        choices=[LearnerLevel.BEGINNER, LearnerLevel.INTERMEDIATE, LearnerLevel.ADVANCED],
        default=LearnerLevel.INTERMEDIATE,
    )
    proficiency_tier = serializers.IntegerField(min_value=1, max_value=10, required=False, allow_null=True)
    options = serializers.JSONField(required=False, allow_null=True)
    correct_answer = serializers.CharField(required=False, allow_blank=True, default="")
    explanation = serializers.CharField(required=False, allow_blank=True, default="")
    topic_id = serializers.IntegerField(required=False, allow_null=True)
    topic_name = serializers.CharField(required=False, allow_blank=True, default="")
    figure_id = serializers.CharField(required=False, allow_blank=True, default="")
    drive_file_id = serializers.CharField(required=False, allow_blank=True, default="")
    diagram_url = serializers.CharField(required=False, allow_blank=True, default="")
    image_caption = serializers.CharField(required=False, allow_blank=True, default="")
    save_to_bank = serializers.BooleanField(default=False)


class CustomEvaluationPaperSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=255)
    instructions = serializers.CharField(required=False, allow_blank=True, default="")
    subject = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    chapter_id = serializers.IntegerField(required=False, allow_null=True)
    duration_minutes = serializers.IntegerField(min_value=5, max_value=600, default=60)
    target_tier = serializers.IntegerField(min_value=1, max_value=10, required=False, allow_null=True)
    bank_questions = serializers.ListField(
        child=serializers.DictField(), required=False, default=list
    )
    custom_questions = CustomQuestionItemSerializer(many=True, required=False, default=list)
    finalize = serializers.BooleanField(default=True)
    deliver_to_student_id = serializers.IntegerField(required=False, allow_null=True)
    tier_request_id = serializers.IntegerField(required=False, allow_null=True)


class CustomEvaluationPaperCreateView(APIView):
    """
    POST /api/papers/custom-evaluation-paper/
    Creates a customized paper mixing questions from any tier + teacher-authored
    questions (any format, any marks, optional visual/diagram upload), optionally
    saves custom questions to the Question Bank, finalizes, delivers to a student,
    and attaches the delivery to a TierRequest.
    """

    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser]

    @transaction.atomic
    def post(self, request):
        caller = request.user
        if not _is_teacher_or_admin(caller):
            return Response(
                {"detail": "Only teachers and admins can create custom evaluation papers."},
                status=status.HTTP_403_FORBIDDEN,
            )

        ser = CustomEvaluationPaperSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data

        bank_items = data.get("bank_questions") or []
        custom_items = data.get("custom_questions") or []
        if not bank_items and not custom_items:
            return Response(
                {"detail": "Add at least one bank or custom question to create the evaluation paper."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        chapter = None
        if data.get("chapter_id"):
            chapter = Chapter.objects.filter(pk=data["chapter_id"]).first()

        subject = (data.get("subject") or "").strip()
        if not subject and chapter and chapter.book_id:
            subject = chapter.book.subject or ""

        snapshot: list[dict[str, Any]] = []
        figure_registry: list[dict[str, Any]] = []
        saved_bank_ids: list[int] = []
        total_marks = Decimal("0")
        next_temp_id = 900000

        # 1. Add selected questions from any tier
        for raw in bank_items:
            q_text = (raw.get("question_text") or "").strip()
            if not q_text:
                continue
            marks = Decimal(str(raw.get("marks") or 1))
            total_marks += marks
            q_id = raw.get("question_id") or raw.get("id")
            if not isinstance(q_id, int):
                q_id = next_temp_id
                next_temp_id += 1
            fig_id = (raw.get("figure_id") or "").strip()
            diag_url = (raw.get("diagram_url") or raw.get("image_url") or "").strip()
            entry = {
                "id": q_id,
                "question_id": q_id,
                "question_text": q_text,
                "question_type": (raw.get("question_type") or "SHORT_ANSWER").upper(),
                "marks": float(marks),
                "difficulty": (raw.get("difficulty") or "MEDIUM").upper(),
                "learner_level": (raw.get("learner_level") or "INTERMEDIATE").upper(),
                "proficiency_tier": raw.get("proficiency_tier"),
                "options": raw.get("options"),
                "correct_answer": raw.get("correct_answer") or "",
                "explanation": raw.get("explanation") or "",
                "topic_name": raw.get("topic_name") or "",
                "source": raw.get("source") or "BANK",
            }
            if fig_id or diag_url:
                entry["figure_id"] = fig_id
                entry["diagram_url"] = diag_url
                if fig_id:
                    figure_registry.append(
                        {
                            "figure_id": fig_id,
                            "drive_file_id": raw.get("drive_file_id") or "",
                            "diagram_url": diag_url,
                        }
                    )
            snapshot.append(entry)

        # 2. Add teacher-authored custom questions (any format, any marks, optional diagram & save_to_bank)
        validation_enabled = bool(getattr(caller.school, "validation_workflow_enabled", False))
        for item in custom_items:
            marks = Decimal(str(item["marks"]))
            total_marks += marks
            raw_type = (item.get("question_type") or "SHORT_ANSWER").strip().upper()
            fig_id = (item.get("figure_id") or "").strip()
            drive_file_id = (item.get("drive_file_id") or "").strip()
            diag_url = (item.get("diagram_url") or "").strip()
            if fig_id and not diag_url:
                diag_url = f"/api/papers/diagram-asset/{fig_id}/"

            saved_q_id: int | None = None
            if item.get("save_to_bank"):
                topic = _resolve_or_create_topic(
                    topic_id=item.get("topic_id"),
                    subject=subject or "General",
                    chapter=chapter,
                )
                if topic is not None:
                    mapped_type = _BANK_QUESTION_TYPE_MAP.get(raw_type, QuestionType.SHORT_ANSWER)
                    val_status = (
                        ValidationStatus.SUBMITTED if validation_enabled else ValidationStatus.APPROVED
                    )
                    q_obj = Question.objects.create(
                        topic=topic,
                        question_text=item["question_text"].strip(),
                        question_type=mapped_type,
                        marks=marks,
                        difficulty=item.get("difficulty", Difficulty.MEDIUM),
                        learner_level=item.get("learner_level", LearnerLevel.INTERMEDIATE),
                        bank_source=BankSource.TEACHER,
                        school=caller.school,
                        created_by=caller,
                        options=item.get("options"),
                        correct_answer=item.get("correct_answer") or "",
                        explanation=item.get("explanation") or "",
                        source_reference=(
                            f"Custom diagram: {fig_id}" if fig_id else "Teacher custom evaluation"
                        ),
                        validation_status=val_status,
                        is_active=True,
                    )
                    q_obj.topics.add(topic)
                    saved_q_id = q_obj.id
                    saved_bank_ids.append(q_obj.id)

            final_q_id = saved_q_id if saved_q_id is not None else next_temp_id
            if saved_q_id is None:
                next_temp_id += 1

            entry = {
                "id": final_q_id,
                "question_id": final_q_id,
                "question_text": item["question_text"].strip(),
                "question_type": raw_type,
                "custom_format": raw_type,
                "marks": float(marks),
                "difficulty": item.get("difficulty", Difficulty.MEDIUM),
                "learner_level": item.get("learner_level", LearnerLevel.INTERMEDIATE),
                "proficiency_tier": item.get("proficiency_tier") or data.get("target_tier"),
                "options": item.get("options"),
                "correct_answer": item.get("correct_answer") or "",
                "explanation": item.get("explanation") or "",
                "topic_name": item.get("topic_name") or "",
                "source": "TEACHER_CUSTOM",
                "saved_to_bank": saved_q_id is not None,
            }
            if fig_id or diag_url:
                entry["figure_id"] = fig_id
                entry["drive_file_id"] = drive_file_id
                entry["diagram_url"] = diag_url
                entry["image_caption"] = item.get("image_caption") or ""
                if fig_id:
                    figure_registry.append(
                        {
                            "figure_id": fig_id,
                            "drive_file_id": drive_file_id,
                            "diagram_url": diag_url,
                        }
                    )
            snapshot.append(entry)

        if not snapshot:
            return Response(
                {"detail": "No valid questions remained after processing."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 3. Create Paper + PaperVersion
        should_finalize = bool(data.get("finalize", True))
        paper = Paper.objects.create(
            title=data["title"].strip(),
            instructions=data.get("instructions", ""),
            created_by=caller,
            school=caller.school,
            chapter=chapter,
            subjects=[subject] if subject else [],
            duration_minutes=data.get("duration_minutes", 60),
            total_question_count=len(snapshot),
            specifications={
                "custom_evaluation": True,
                "figures": figure_registry,
                "target_tier": data.get("target_tier"),
            },
            status=PaperStatus.FINALIZED if should_finalize else PaperStatus.DRAFT,
        )
        version = PaperVersion.objects.create(
            paper=paper,
            version_label="A",
            question_snapshot=snapshot,
            total_marks=total_marks,
            proficiency_tier=data.get("target_tier"),
            constraints_used={"custom_evaluation": True, "mixed_tiers": True},
            status=VersionStatus.FINALIZED if should_finalize else VersionStatus.DRAFT,
        )

        # 4. Optional immediate online delivery to a student
        delivery_id: int | None = None
        delivery_obj: Delivery | None = None
        if data.get("deliver_to_student_id"):
            if not should_finalize:
                return Response(
                    {"detail": "Paper must be finalized before delivering to a student."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            stu_qs = User.objects.filter(pk=data["deliver_to_student_id"])
            if caller.school_id is not None:
                stu_qs = stu_qs.filter(school_id=caller.school_id)
            student = stu_qs.first()
            if not student:
                return Response({"detail": "Student not found in your scope."}, status=status.HTTP_404_NOT_FOUND)
            delivery_obj = Delivery.objects.create(
                paper_version=version,
                mode=DeliveryMode.ONLINE,
                status=DeliveryStatus.ACTIVE,
                created_by=caller,
                target_class=student.class_section,
            )
            delivery_obj.assigned_students.add(student)
            delivery_id = delivery_obj.id
            notify_user(
                student,
                title=f"New Evaluation Exam: {paper.title}",
                message=f"Your teacher assigned a customized {subject or 'evaluation'} exam ({float(total_marks)} marks).",
                category=NotificationCategory.EXAM,
                event_type="delivery.assigned",
                action_url=f"/deliveries/{delivery_obj.id}/attempt",
                target_type="delivery",
                target_id=delivery_obj.id,
            )

        # 5. Optional attachment to TierRequest
        tier_request_id: int | None = None
        tier_request_status: str | None = None
        if data.get("tier_request_id"):
            req = TierRequest.objects.select_related("class_section").filter(pk=data["tier_request_id"]).first()
            if not req:
                return Response({"detail": "Tier request not found."}, status=status.HTTP_404_NOT_FOUND)
            if delivery_obj is not None:
                req.evaluation_deliveries.add(delivery_obj)
                if req.status == TierRequestStatus.PENDING:
                    req.status = TierRequestStatus.IN_EVALUATION
                    req.save(update_fields=["status", "updated_at"])
            tier_request_id = req.id
            tier_request_status = req.status

        log_action(
            user=caller,
            action="paper.custom_evaluation_created",
            target=paper,
            metadata={
                "paper_id": paper.id,
                "version_id": version.id,
                "question_count": len(snapshot),
                "total_marks": float(total_marks),
                "saved_bank_count": len(saved_bank_ids),
                "delivery_id": delivery_id,
                "tier_request_id": tier_request_id,
            },
        )
        return Response(
            {
                "paper_id": paper.id,
                "version_id": version.id,
                "version_label": version.version_label,
                "title": paper.title,
                "total_marks": float(total_marks),
                "question_count": len(snapshot),
                "saved_bank_question_ids": saved_bank_ids,
                "delivery_id": delivery_id,
                "tier_request_id": tier_request_id,
                "tier_request_status": tier_request_status,
            },
            status=status.HTTP_201_CREATED,
        )
