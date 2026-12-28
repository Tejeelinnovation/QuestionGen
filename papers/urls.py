"""
URL configuration for the papers app.
"""

from django.urls import path

from .custom_eval_api import (
    AllTierQuestionsView,
    CustomDiagramUploadView,
    CustomEvaluationPaperCreateView,
)
from .random_versions_api import (
    PaperCreateRandomVersionsView,
    PaperRandomVersionsDeliverView,
)
from .views import (
    DeliveryDetailView,
    DeliveryListView,
    PaperDetailView,
    PaperListCreateView,
    PaperSelectQuestionsView,
    PaperVersionCloneView,
    PaperVersionDeliverView,
    PaperVersionDetailView,
    PaperVersionFinalizeView,
    PaperVersionListCreateView,
    PaperVersionPrintView,
    PaperVersionAnswerKeyView,
    PaperVersionDocxExportView,
    PaperVersionPdfExportView,
    PaperPdfInspectView,
    PaperPdfAsyncInspectView,
    PaperPdfInspectJobStatusView,
    PaperPdfInspectCancelView,
    PaperLanguageReportView,
    PaperDiagramAssetView,
    PaperAsyncGenerateView,
    PaperGenerationJobStatusView,
    PaperGenerationJobCancelView,
    PaperTieredAsyncGenerateView,
    PaperFinalizeAllVersionsView,
    PaperTierCoverageView,
    PaperTieredDeliverView,
    PaperTieredZipExportView,
    PaperPackAsyncExportView,
    PaperExportJobStatusView,
    PaperExportJobCancelView,
    PaperExportJobDownloadView,
    PaperDeliverySummaryView,
)

urlpatterns = [
    # Dedicated Diagram Asset Streaming: GET /api/papers/diagram-asset/<figure_id>/
    path("papers/diagram-asset/<str:figure_id>/", PaperDiagramAssetView.as_view(), name="paper-diagram-asset"),
    # Phase 2: Custom evaluation diagram upload, all-tier browser & custom paper creation
    path("papers/custom-diagram-upload/", CustomDiagramUploadView.as_view(), name="paper-custom-diagram-upload"),
    path("papers/all-tier-questions/", AllTierQuestionsView.as_view(), name="paper-all-tier-questions"),
    path("papers/custom-evaluation-paper/", CustomEvaluationPaperCreateView.as_view(), name="paper-custom-evaluation-create"),
    # Fast In-Memory PDF Inspector: POST /api/papers/inspect-pdf/
    path("papers/inspect-pdf/", PaperPdfInspectView.as_view(), name="paper-pdf-inspect"),
    # Full-Document RAM-Safe Async PDF Inspector: POST /api/papers/inspect-pdf-async/
    path("papers/inspect-pdf-async/", PaperPdfAsyncInspectView.as_view(), name="paper-pdf-inspect-async"),
    # Poll PDF Inspection Progress: GET /api/papers/inspect-jobs/<uuid:job_id>/
    path("papers/inspect-jobs/<uuid:job_id>/", PaperPdfInspectJobStatusView.as_view(), name="paper-pdf-inspect-status"),
    path("papers/inspect-jobs/<uuid:job_id>/cancel/", PaperPdfInspectCancelView.as_view(), name="paper-pdf-inspect-cancel"),
    # Paper shell list & create: GET /api/papers/, POST /api/papers/
    path("papers/", PaperListCreateView.as_view(), name="paper-list-create"),
    # Paper detail: GET /api/papers/{id}/
    path("papers/<int:pk>/", PaperDetailView.as_view(), name="paper-detail"),
    # Language report & Stage 02 selector options: GET /api/papers/{id}/language-report/
    path("papers/<int:pk>/language-report/", PaperLanguageReportView.as_view(), name="paper-language-report"),
    # Select candidate questions: POST /api/papers/{id}/select-questions/
    path("papers/<int:pk>/select-questions/", PaperSelectQuestionsView.as_view(), name="paper-select-questions"),
    # Paced async generation for large PDFs: POST /api/papers/{id}/generate-async/
    path("papers/<int:pk>/generate-async/", PaperAsyncGenerateView.as_view(), name="paper-generate-async"),
    # Poll async generation progress: GET /api/papers/{id}/generation-jobs/{job_id}/
    path("papers/<int:pk>/generation-jobs/<uuid:job_id>/", PaperGenerationJobStatusView.as_view(), name="paper-generation-job-status"),
    path("papers/<int:pk>/generation-jobs/<uuid:job_id>/cancel/", PaperGenerationJobCancelView.as_view(), name="paper-generation-job-cancel"),
    # Multi-tier + custom paraphrased sets async generator: POST /api/papers/{id}/generate-tiered-async/
    path("papers/<int:pk>/generate-tiered-async/", PaperTieredAsyncGenerateView.as_view(), name="paper-generate-tiered-async"),
    # Bulk finalize all draft versions: POST /api/papers/{id}/finalize-all/
    path("papers/<int:pk>/finalize-all/", PaperFinalizeAllVersionsView.as_view(), name="paper-finalize-all"),
    # Phase 4: Class tier-coverage check & tier-locked random dispatch
    path("papers/<int:pk>/tier-coverage/", PaperTierCoverageView.as_view(), name="paper-tier-coverage"),
    path("papers/<int:pk>/deliver-tiered/", PaperTieredDeliverView.as_view(), name="paper-deliver-tiered"),
    # Mode 2: Random Versions (Shuffle Order + Even Random Class Assignment)
    path("papers/<int:pk>/create-random-versions/", PaperCreateRandomVersionsView.as_view(), name="paper-create-random-versions"),
    path("papers/<int:pk>/deliver-random-versions/", PaperRandomVersionsDeliverView.as_view(), name="paper-deliver-random-versions"),
    # Phase 5 + Async Disk-Backed ZIP Print Pack Export & Paper Batch Delivery Summary
    path("papers/<int:pk>/export-tiered-zip/", PaperTieredZipExportView.as_view(), name="paper-export-tiered-zip"),
    path("papers/<int:pk>/export-pack-async/", PaperPackAsyncExportView.as_view(), name="paper-export-pack-async"),
    path("papers/<int:pk>/export-jobs/<uuid:job_id>/", PaperExportJobStatusView.as_view(), name="paper-export-job-status"),
    path("papers/<int:pk>/export-jobs/<uuid:job_id>/cancel/", PaperExportJobCancelView.as_view(), name="paper-export-job-cancel"),
    path("papers/<int:pk>/export-jobs/<uuid:job_id>/download/", PaperExportJobDownloadView.as_view(), name="paper-export-job-download"),
    path("papers/<int:pk>/delivery-summary/", PaperDeliverySummaryView.as_view(), name="paper-delivery-summary"),
    # Paper versions: GET /api/papers/{id}/versions/, POST /api/papers/{id}/versions/
    path("papers/<int:pk>/versions/", PaperVersionListCreateView.as_view(), name="paper-version-list-create"),
    # Version detail: GET /api/papers/{id}/versions/{version_id}/
    path("papers/<int:pk>/versions/<int:version_pk>/", PaperVersionDetailView.as_view(), name="paper-version-detail"),
    # Finalize version: POST /api/papers/{id}/versions/{version_id}/finalize/
    path("papers/<int:pk>/versions/<int:version_pk>/finalize/", PaperVersionFinalizeView.as_view(), name="paper-version-finalize"),
    # Clone version: POST /api/papers/{id}/versions/{version_id}/clone/
    path("papers/<int:pk>/versions/<int:version_pk>/clone/", PaperVersionCloneView.as_view(), name="paper-version-clone"),
    # Deliver version: POST /api/papers/{id}/versions/{version_id}/deliver/
    path("papers/<int:pk>/versions/<int:version_pk>/deliver/", PaperVersionDeliverView.as_view(), name="paper-version-deliver"),
    # Print layout: GET /api/papers/{id}/versions/{version_id}/print/
    path("papers/<int:pk>/versions/<int:version_pk>/print/", PaperVersionPrintView.as_view(), name="paper-version-print"),
    # Teacher Answer Key & Solution Scheme: GET /api/papers/{id}/versions/{version_id}/answer-key/
    path("papers/<int:pk>/versions/<int:version_pk>/answer-key/", PaperVersionAnswerKeyView.as_view(), name="paper-version-answer-key"),
    # Microsoft Word (.docx) & Direct Board PDF Exports
    path("papers/<int:pk>/versions/<int:version_pk>/export-docx/", PaperVersionDocxExportView.as_view(), name="paper-version-export-docx"),
    path("papers/<int:pk>/versions/<int:version_pk>/export-pdf/", PaperVersionPdfExportView.as_view(), name="paper-version-export-pdf"),
    # Deliveries: GET /api/deliveries/, GET /api/deliveries/{id}/
    path("deliveries/", DeliveryListView.as_view(), name="delivery-list"),
    path("deliveries/<int:pk>/", DeliveryDetailView.as_view(), name="delivery-detail"),
]
