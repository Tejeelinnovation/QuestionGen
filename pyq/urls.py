from django.urls import path

from .views import (
    PastPaperBatchUploadView,
    PastPaperDetailView,
    PastPaperImportVersionView,
    PastPaperListView,
    PastPaperVisualDeleteView,
    PyqReportAnalyzeView,
    PyqReportDetailView,
    PyqReportDocxExportView,
    PyqReportListView,
)

urlpatterns = [
    path("papers/", PastPaperListView.as_view(), name="pyq-paper-list"),
    path("papers/upload-batch/", PastPaperBatchUploadView.as_view(), name="pyq-paper-upload-batch"),
    path("papers/import-version/", PastPaperImportVersionView.as_view(), name="pyq-paper-import-version"),
    path("papers/<int:pk>/visuals/<str:asset_id>/", PastPaperVisualDeleteView.as_view(), name="pyq-paper-visual-delete"),
    path("papers/<int:pk>/", PastPaperDetailView.as_view(), name="pyq-paper-detail"),
    path("reports/", PyqReportListView.as_view(), name="pyq-report-list"),
    path("reports/analyze/", PyqReportAnalyzeView.as_view(), name="pyq-report-analyze"),
    path("reports/<int:pk>/", PyqReportDetailView.as_view(), name="pyq-report-detail"),
    path("reports/<int:pk>/export-docx/", PyqReportDocxExportView.as_view(), name="pyq-report-export-docx"),
]
