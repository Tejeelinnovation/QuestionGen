"""Serializers for the PYQ app."""

from __future__ import annotations

from rest_framework import serializers

from .models import PastPaperDocument, PyqAnalysisReport


class PastPaperDocumentListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for listing past paper stock without heavy questions_json."""

    school_name = serializers.CharField(source="school.name", read_only=True, default=None)
    uploaded_by_username = serializers.CharField(
        source="uploaded_by.username", read_only=True, default=None
    )
    is_global = serializers.SerializerMethodField()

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
            "subject",
            "medium",
            "include_global_stock",
            "textbook_enriched",
            "matched_textbook_titles",
            "years_covered",
            "papers_analyzed_count",
            "total_questions_analyzed",
            "status",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_is_global(self, obj: PyqAnalysisReport) -> bool:
        return obj.school_id is None


class PyqAnalysisReportDetailSerializer(PyqAnalysisReportListSerializer):
    class Meta(PyqAnalysisReportListSerializer.Meta):
        fields = PyqAnalysisReportListSerializer.Meta.fields + [
            "paper_ids",
            "topic_stats_json",
            "repeated_clusters_json",
            "summary_notes_json",
        ]
