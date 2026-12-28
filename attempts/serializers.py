"""
Serializers for the attempts app.

Handles:
- Attempt start & resume (student exam sitting representation WITHOUT correct answers)
- Incremental answer saves
- Attempt submit response
- Student vs Teacher result representations
- Delivery results roster for teachers
- Manual evaluation / grading
"""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from .exam_sections import build_exam_sections_payload
from .models import Answer, Attempt, AttemptStatus


class AttemptQuestionStudentSerializer(serializers.Serializer):
    """
    Representation of a question during an active sitting.
    STRICTLY EXCLUDES correct_answer and correct_answer_en.
    """

    question_id = serializers.IntegerField()
    question_text = serializers.CharField()
    question_text_en = serializers.CharField(required=False, allow_blank=True, default="")
    question_type = serializers.CharField()
    marks = serializers.FloatField()
    options = serializers.JSONField(allow_null=True)
    options_en = serializers.JSONField(required=False, allow_null=True)
    language_meta = serializers.JSONField(required=False, allow_null=True)
    diagram = serializers.JSONField(required=False, allow_null=True)
    case_study_passage = serializers.CharField(required=False, allow_blank=True, default="")
    section_code = serializers.CharField(required=False, allow_blank=True, default="A")
    section_question_number = serializers.IntegerField(required=False, default=1)
    global_question_number = serializers.IntegerField(required=False, default=1)
    student_response = serializers.CharField(allow_blank=True, default="")


class AttemptStartResponseSerializer(serializers.Serializer):
    """
    Response for GET /api/deliveries/{id}/start/
    """

    attempt_id = serializers.IntegerField(source="id")
    delivery_id = serializers.IntegerField()
    paper_title = serializers.CharField(source="delivery.paper_version.paper.title")
    instructions = serializers.SerializerMethodField()
    default_instructions_used = serializers.SerializerMethodField()
    version_label = serializers.CharField(source="delivery.paper_version.version_label")
    total_marks = serializers.DecimalField(source="max_score", max_digits=6, decimal_places=2)
    status = serializers.CharField()
    started_at = serializers.DateTimeField()
    duration_minutes = serializers.IntegerField(source="delivery.paper_version.paper.duration_minutes", default=60)
    warning_count = serializers.IntegerField(default=0)
    exam_security_enabled = serializers.SerializerMethodField()
    available_until = serializers.DateTimeField(source="delivery.available_until", allow_null=True)
    output_language = serializers.SerializerMethodField()
    header_labels = serializers.SerializerMethodField()
    sections = serializers.SerializerMethodField()
    questions = serializers.SerializerMethodField()

    def _get_section_bundle(self, obj: Attempt) -> dict[str, Any]:
        cache_dict = getattr(self, "_section_bundle_cache", None)
        if cache_dict is None:
            cache_dict = {}
            self._section_bundle_cache = cache_dict
        if obj.id not in cache_dict:
            cache_dict[obj.id] = build_exam_sections_payload(obj.delivery.paper_version)
        return cache_dict[obj.id]

    def get_instructions(self, obj: Attempt) -> str:
        return self._get_section_bundle(obj)["instructions"]

    def get_default_instructions_used(self, obj: Attempt) -> bool:
        return bool(self._get_section_bundle(obj)["default_instructions_used"])

    def get_output_language(self, obj: Attempt) -> str:
        return self._get_section_bundle(obj)["output_language"]

    def get_header_labels(self, obj: Attempt) -> dict[str, Any]:
        return self._get_section_bundle(obj)["header_labels"]

    def get_sections(self, obj: Attempt) -> list[dict[str, Any]]:
        return self._get_section_bundle(obj)["sections"]

    def get_exam_security_enabled(self, obj: Attempt) -> bool:
        school_id = getattr(obj.student, "school_id", None)
        if not school_id:
            return True
        from schools.models import School
        cfg = School.objects.filter(pk=school_id).values_list("config", flat=True).first()
        if isinstance(cfg, dict):
            return bool(cfg.get("exam_security_enabled", True))
        return True

    def get_questions(self, obj: Attempt) -> list[dict[str, Any]]:
        # Map existing answers by question_id for student_response
        answers_by_qid = {a.question_id: a.student_response for a in obj.answers.all()}
        snapshot_list = obj.delivery.paper_version.question_snapshot
        bundle = self._get_section_bundle(obj)
        q_sec_map = bundle["question_section_map"]

        questions = []
        for idx, q in enumerate(snapshot_list, start=1):
            qid = q.get("question_id")
            sec_info = q_sec_map.get(qid, {})
            questions.append({
                "question_id": qid,
                "question_text": q.get("question_text"),
                "question_text_en": q.get("question_text_en") or "",
                "question_type": q.get("question_type"),
                "marks": float(q.get("marks", 0)),
                "options": q.get("options"),
                "options_en": q.get("options_en"),
                "language_meta": q.get("language_meta"),
                "diagram": _extract_snapshot_diagram(q),
                "case_study_passage": q.get("case_study_passage") or "",
                "section_code": sec_info.get("section_code", "A"),
                "section_question_number": sec_info.get("section_question_number", idx),
                "global_question_number": sec_info.get("global_question_number", idx),
                "student_response": answers_by_qid.get(qid, ""),
            })
        return questions


class AnswerUpdateSerializer(serializers.Serializer):
    student_response = serializers.CharField(
        allow_blank=True,
        required=True,
        help_text="Student's answer text or selected option key.",
    )


class AttemptSubmitResponseSerializer(serializers.ModelSerializer):
    paper_title = serializers.CharField(source="delivery.paper_version.paper.title", read_only=True)
    score = serializers.FloatField(read_only=True, allow_null=True)
    max_score = serializers.FloatField(read_only=True)
    message = serializers.SerializerMethodField()

    class Meta:
        model = Attempt
        fields = [
            "id",
            "delivery",
            "paper_title",
            "status",
            "score",
            "max_score",
            "started_at",
            "submitted_at",
            "progression_outcome",
            "message",
        ]

    def get_message(self, obj: Attempt) -> str:
        if obj.status == AttemptStatus.EVALUATED:
            return "Attempt submitted and fully evaluated."
        return (
            "Attempt submitted successfully. Objective questions auto-graded; "
            "descriptive questions are pending manual review."
        )


def _extract_snapshot_diagram(snap: dict[str, Any]) -> dict[str, Any] | None:
    """Return diagram metadata dict from a question snapshot, supporting both structured and legacy shapes."""
    diag = snap.get("diagram")
    if isinstance(diag, dict) and (diag.get("image_url") or diag.get("title") or diag.get("caption")):
        return diag
    diag_url = snap.get("diagram_url")
    if isinstance(diag_url, str) and diag_url.strip():
        return {"image_url": diag_url.strip(), "title": snap.get("diagram_title") or ""}
    return None


class StudentAttemptResultSerializer(serializers.ModelSerializer):
    paper_title = serializers.CharField(source="delivery.paper_version.paper.title", read_only=True)
    instructions = serializers.SerializerMethodField()
    default_instructions_used = serializers.SerializerMethodField()
    output_language = serializers.SerializerMethodField()
    header_labels = serializers.SerializerMethodField()
    sections = serializers.SerializerMethodField()
    score = serializers.SerializerMethodField()
    max_score = serializers.FloatField(read_only=True)
    is_evaluation_pending = serializers.SerializerMethodField()
    evaluation_message = serializers.SerializerMethodField()
    answers = serializers.SerializerMethodField()

    class Meta:
        model = Attempt
        fields = [
            "id",
            "delivery",
            "paper_title",
            "instructions",
            "default_instructions_used",
            "output_language",
            "header_labels",
            "sections",
            "status",
            "score",
            "max_score",
            "warning_count",
            "is_evaluation_pending",
            "evaluation_message",
            "progression_outcome",
            "started_at",
            "submitted_at",
            "answers",
        ]

    def _get_section_bundle(self, obj: Attempt) -> dict[str, Any]:
        cache_dict = getattr(self, "_section_bundle_cache", None)
        if cache_dict is None:
            cache_dict = {}
            self._section_bundle_cache = cache_dict
        if obj.id not in cache_dict:
            cache_dict[obj.id] = build_exam_sections_payload(obj.delivery.paper_version)
        return cache_dict[obj.id]

    def get_instructions(self, obj: Attempt) -> str:
        return self._get_section_bundle(obj)["instructions"]

    def get_default_instructions_used(self, obj: Attempt) -> bool:
        return bool(self._get_section_bundle(obj)["default_instructions_used"])

    def get_output_language(self, obj: Attempt) -> str:
        return self._get_section_bundle(obj)["output_language"]

    def get_header_labels(self, obj: Attempt) -> dict[str, Any]:
        return self._get_section_bundle(obj)["header_labels"]

    def get_sections(self, obj: Attempt) -> list[dict[str, Any]]:
        return self._get_section_bundle(obj)["sections"]

    def get_is_evaluation_pending(self, obj: Attempt) -> bool:
        return obj.status != AttemptStatus.EVALUATED

    def get_evaluation_message(self, obj: Attempt) -> str | None:
        if obj.status != AttemptStatus.EVALUATED:
            return (
                "Your test has been submitted. Evaluation is currently in progress by your teacher. "
                "Detailed marks and solutions will be made visible once all questions are graded."
            )
        return None

    def get_score(self, obj: Attempt) -> float | None:
        return float(obj.score) if obj.score is not None else 0.0

    def get_answers(self, obj: Attempt) -> list[dict[str, Any]]:
        is_pending = obj.status != AttemptStatus.EVALUATED
        q_sec_map = self._get_section_bundle(obj)["question_section_map"]
        results = []
        for idx, ans in enumerate(obj.answers.all().order_by("id"), start=1):
            snap = ans.question_snapshot
            q_type = snap.get("question_type")
            ans_pending = (q_type in ["SHORT_ANSWER", "LONG_ANSWER"] and ans.marks_awarded is None) or is_pending
            sec_info = q_sec_map.get(ans.question_id, {})

            item: dict[str, Any] = {
                "question_id": ans.question_id,
                "question_text": snap.get("question_text"),
                "question_text_en": snap.get("question_text_en") or "",
                "question_type": q_type,
                "max_marks": float(snap.get("marks", 0)),
                "options": snap.get("options"),
                "options_en": snap.get("options_en"),
                "language_meta": snap.get("language_meta"),
                "diagram": _extract_snapshot_diagram(snap),
                "case_study_passage": snap.get("case_study_passage") or "",
                "section_code": sec_info.get("section_code", "A"),
                "section_question_number": sec_info.get("section_question_number", idx),
                "global_question_number": sec_info.get("global_question_number", idx),
                "student_response": ans.student_response,
                "is_correct": None if is_pending else ans.is_correct,
                "marks_awarded": None if is_pending else (float(ans.marks_awarded) if ans.marks_awarded is not None else None),
                "pending_manual_review": ans_pending,
                "grading_source": ans.grading_source,
                "ai_confidence": ans.ai_confidence,
                "ai_feedback": "" if is_pending else ans.ai_feedback,
                "teacher_overridden": ans.teacher_overridden,
            }
            if not is_pending:
                item["correct_answer"] = snap.get("correct_answer")
                if snap.get("correct_answer_en"):
                    item["correct_answer_en"] = snap.get("correct_answer_en")
            results.append(item)
        return results


class TeacherAttemptResultSerializer(StudentAttemptResultSerializer):
    student_id = serializers.IntegerField(source="student.id", read_only=True)
    student_username = serializers.CharField(source="student.username", read_only=True)

    class Meta(StudentAttemptResultSerializer.Meta):
        fields = StudentAttemptResultSerializer.Meta.fields + [
            "student_id",
            "student_username",
            "proctoring_logs",
        ]

    def get_score(self, obj: Attempt) -> float | None:
        return float(obj.score) if obj.score is not None else 0.0

    def get_answers(self, obj: Attempt) -> list[dict[str, Any]]:
        q_sec_map = self._get_section_bundle(obj)["question_section_map"]
        results = []
        for idx, ans in enumerate(obj.answers.all().order_by("id"), start=1):
            snap = ans.question_snapshot
            q_type = snap.get("question_type")
            needs_grading = q_type in ["SHORT_ANSWER", "LONG_ANSWER"] and ans.marks_awarded is None
            sec_info = q_sec_map.get(ans.question_id, {})

            results.append({
                "answer_id": ans.id,
                "question_id": ans.question_id,
                "question_text": snap.get("question_text"),
                "question_text_en": snap.get("question_text_en") or "",
                "question_type": q_type,
                "max_marks": float(snap.get("marks", 0)),
                "student_response": ans.student_response,
                "correct_answer": snap.get("correct_answer"),
                "correct_answer_en": snap.get("correct_answer_en") or "",
                "options": snap.get("options"),
                "options_en": snap.get("options_en"),
                "language_meta": snap.get("language_meta"),
                "diagram": _extract_snapshot_diagram(snap),
                "case_study_passage": snap.get("case_study_passage") or "",
                "section_code": sec_info.get("section_code", "A"),
                "section_question_number": sec_info.get("section_question_number", idx),
                "global_question_number": sec_info.get("global_question_number", idx),
                "is_correct": ans.is_correct,
                "marks_awarded": float(ans.marks_awarded) if ans.marks_awarded is not None else None,
                "negative_deduction": float(ans.negative_deduction or 0),
                "needs_grading": needs_grading,
                "grading_source": ans.grading_source,
                "ai_marks_suggested": float(ans.ai_marks_suggested) if ans.ai_marks_suggested is not None else None,
                "ai_confidence": ans.ai_confidence,
                "ai_feedback": ans.ai_feedback,
                "rubric_breakdown": ans.rubric_breakdown or [],
                "teacher_overridden": ans.teacher_overridden,
                "needs_review": ans.grading_source == "AI_NEEDS_REVIEW",
            })
        return results


from decimal import Decimal

class ManualGradeSerializer(serializers.Serializer):
    marks_awarded = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=Decimal("0.0"),
        required=True,
        help_text="Marks awarded to this response.",
    )
    is_correct = serializers.BooleanField(
        required=False,
        allow_null=True,
        help_text="Whether the answer is considered correct (optional).",
    )


class DeliveryResultsRosterSerializer(serializers.Serializer):
    delivery_id = serializers.IntegerField()
    paper_title = serializers.CharField()
    version_label = serializers.CharField()
    total_marks = serializers.IntegerField()
    total_students_assigned = serializers.IntegerField()
    attempts_count = serializers.IntegerField()
    submitted_count = serializers.IntegerField()
    evaluated_count = serializers.IntegerField()
    attempts = serializers.ListField(child=serializers.DictField())
