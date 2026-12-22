"""
URL configuration for the core app (system audit logs).
"""

from django.urls import path
from .notifications_api import (
    NotificationAutoReadView,
    NotificationListView,
    NotificationMarkAllReadView,
    NotificationMarkReadView,
    NotificationUnreadCountView,
)
from .views import AIQuotaMeterView, AuditLogListView, BenchmarkResultsView, HealthCheckView

urlpatterns = [
    path("health/", HealthCheckView.as_view(), name="health-check"),
    path("health/readiness/", HealthCheckView.as_view(), name="health-check-readiness"),
    path("audit-logs/", AuditLogListView.as_view(), name="audit-log-list"),
    path("benchmark-results/", BenchmarkResultsView.as_view(), name="benchmark-results"),
    path("ai-quota/", AIQuotaMeterView.as_view(), name="ai-quota-meter"),
    path("notifications/", NotificationListView.as_view(), name="notification-list"),
    path("notifications/unread-count/", NotificationUnreadCountView.as_view(), name="notification-unread-count"),
    path("notifications/<int:pk>/read/", NotificationMarkReadView.as_view(), name="notification-mark-read"),
    path("notifications/mark-all-read/", NotificationMarkAllReadView.as_view(), name="notification-mark-all-read"),
    path("notifications/auto-read/", NotificationAutoReadView.as_view(), name="notification-auto-read"),
]
