"""
Root URL configuration for the Question Generation System.
"""

from django.contrib import admin
from django.urls import include, path

from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)

from core.views import ApiRootView, HealthCheckView
from users.urls import auth_urlpatterns, users_urlpatterns

urlpatterns = [
    # Container Platform Liveness & Readiness Probes (Root Aliases)
    path("healthz/", HealthCheckView.as_view(), name="healthz"),
    path("readyz/", HealthCheckView.as_view(), name="readyz"),

    # API Landing & Service Discovery
    path("", ApiRootView.as_view(), name="api-root"),

    # OpenAPI 3.0 Schema & Interactive Documentation
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),

    # Django admin
    path("admin/", admin.site.urls),

    # Auth endpoints: login, logout, me, token refresh
    path("api/auth/", include((auth_urlpatterns, "auth"), namespace="auth")),

    # User management: list, create, update, permission grant/revoke
    path("api/users/", include((users_urlpatterns, "users"), namespace="users")),

    # Content: books, chapters, topics, questions (read-only browsing)
    path("api/", include(("content.urls", "content"), namespace="content")),

    # Papers, versions, delivery
    path("api/", include(("papers.urls", "papers"), namespace="papers")),

    # Attempts, answers, scoring, results
    path("api/", include(("attempts.urls", "attempts"), namespace="attempts")),

    # Schools tenant management
    path("api/schools/", include(("schools.urls", "schools"), namespace="schools")),

    # Content Ingestion & Training Dataset Collection
    path("api/ingest/", include(("content_ingestion.urls", "content_ingestion"), namespace="content_ingestion")),

    # Past Year Papers & Topic Revision Notes Analyzer
    path("api/pyq/", include(("pyq.urls", "pyq"), namespace="pyq")),

    # System audit logs & proctoring metrics
    path("api/", include(("core.urls", "core"), namespace="core")),
]

from django.conf import settings
from django.conf.urls.static import static

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
