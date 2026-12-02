from django.contrib import admin

from .models import PastPaperDocument, PyqAnalysisReport


@admin.register(PastPaperDocument)
class PastPaperDocumentAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "title",
        "board",
        "standard",
        "subject",
        "medium",
        "exam_year",
        "source_type",
        "school",
        "question_count",
        "total_marks",
    )
    list_filter = ("source_type", "board", "standard", "medium", "exam_year")
    search_fields = ("title", "subject", "board")
    readonly_fields = ("content_hash", "created_at", "updated_at")


@admin.register(PyqAnalysisReport)
class PyqAnalysisReportAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "title",
        "board",
        "standard",
        "subject",
        "medium",
        "status",
        "papers_analyzed_count",
        "total_questions_analyzed",
        "textbook_enriched",
        "school",
    )
    list_filter = ("status", "board", "standard", "textbook_enriched")
    search_fields = ("title", "subject", "board")
    readonly_fields = ("created_at", "updated_at")
