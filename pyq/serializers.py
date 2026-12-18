"""Serializers for the PYQ app."""

from __future__ import annotations

from rest_framework import serializers

from schools.models import ClassSection
from .models import PastPaperDocument, PyqAnalysisReport


class PastPaperDocumentListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for listing past paper stock without heavy questions_json."""

    school_name = serializers.CharField(source="school.name", read_only=True, default=None)
    uploaded_by_username = serializers.CharField(
        source="uploaded_by.username", read_only=True, default=None
    )
    is_global = serializers.SerializerMethodField()
    academic_level_display = serializers.CharField(read_only=True)

    class Meta:
        model = PastPaperDocument
        fields = [
            "id",
            "school",
            "school_name",
            "is_global",
            "uploaded_by",
            "uploaded_by_username",
            "source_type",
            "title",
            "board",
            "standard",
            "academic_level",
            "academic_level_display",
            "subject",
            "medium",
            "exam_year",
            "exam_session",
            "question_count",
            "total_marks",
            "extraction_metadata",
            "created_at",
        ]
        read_only_fields = fields

    def get_is_global(self, obj: PastPaperDocument) -> bool:
        return obj.school_id is None


class PastPaperDocumentDetailSerializer(PastPaperDocumentListSerializer):
    class Meta(PastPaperDocumentListSerializer.Meta):
        fields = PastPaperDocumentListSerializer.Meta.fields + ["questions_json"]


class PyqAnalysisReportListSerializer(serializers.ModelSerializer):
    """Lightweight list serializer for PYQ Trend & Summary Notes reports."""

    school_name = serializers.CharField(source="school.name", read_only=True, default=None)
    created_by_username = serializers.CharField(
        source="created_by.username", read_only=True, default=None
    )
    is_global = serializers.SerializerMethodField()
    academic_level_display = serializers.CharField(read_only=True)
    can_publish_to_institute = serializers.SerializerMethodField()
    publish_blocked_reason = serializers.SerializerMethodField()

    class Meta:
        model = PyqAnalysisReport
        fields = [
            "id",
            "school",
            "school_name",
            "is_global",
            "created_by",
            "created_by_username",
            "title",
            "board",
            "standard",
            "academic_level",
            "academic_level_display",
            "subject",
            "medium",
            "include_global_stock",
            "textbook_enriched",
            "matched_textbook_titles",
            "years_covered",
            "papers_analyzed_count",
            "total_questions_analyzed",
            "status",
            "can_publish_to_institute",
            "publish_blocked_reason",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_is_global(self, obj: PyqAnalysisReport) -> bool:
        return obj.school_id is None

    def _school_levels_for(self, school_id: int | None) -> tuple[set[int], set[str]]:
        if not school_id:
            return set(), set()
        cache = getattr(self, "_school_levels_cache", None)
        if cache is None:
            cache = {}
            self._school_levels_cache = cache
        if school_id not in cache:
            sections = list(ClassSection.objects.filter(school_id=school_id))
            stds = {int(s.standard) for s in sections if s.standard is not None}
            levels = {s.academic_level.strip().lower() for s in sections if s.academic_level}
            for s in sections:
                if s.program:
                    levels.add(s.program.strip().lower())
            cache[school_id] = (stds, levels)
        return cache[school_id]

    def get_can_publish_to_institute(self, obj: PyqAnalysisReport) -> bool:
        if obj.school_id is None:
            return True
        stds, levels = self._school_levels_for(obj.school_id)
        if obj.standard is not None and int(obj.standard) in stds:
            return True
        lvl = (obj.academic_level or "").strip().lower()
        if lvl and lvl in levels:
            return True
        return False

    def get_publish_blocked_reason(self, obj: PyqAnalysisReport) -> str | None:
        if self.get_can_publish_to_institute(obj):
            return None
        lvl_label = obj.academic_level_display
        return (
            f"{lvl_label} is not set up in your institute yet. "
            f"Ask your School Admin to add {lvl_label} before publishing to students."
        )


class PyqAnalysisReportDetailSerializer(PyqAnalysisReportListSerializer):
    class Meta(PyqAnalysisReportListSerializer.Meta):
        fields = PyqAnalysisReportListSerializer.Meta.fields + [
            "paper_ids",
            "topic_stats_json",
            "repeated_clusters_json",
            "summary_notes_json",
        ]
