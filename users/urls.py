"""
URL configuration for the users app.

Auth endpoints:
    POST   /api/auth/login/
    POST   /api/auth/logout/
    GET    /api/auth/me/
    POST   /api/auth/token/refresh/    (SimpleJWT built-in refresh)

User management endpoints:
    GET    /api/users/
    POST   /api/users/
    PATCH  /api/users/{id}/
    POST   /api/users/{id}/permissions/
    DELETE /api/users/{id}/permissions/{capability}/
"""

from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from .views import (
    ChangePasswordView,
    DemoTicketConsumeView,
    DemoTicketGenerateView,
    LoginView,
    LogoutView,
    MeView,
    PasswordResetConfirmView,
    PasswordResetRequestView,
    UserViewSet,
)

# Auth URL patterns — mounted at /api/auth/ in root urls.py
auth_urlpatterns = [
    path("login/", LoginView.as_view(), name="auth-login"),
    path("logout/", LogoutView.as_view(), name="auth-logout"),
    path("me/", MeView.as_view(), name="auth-me"),
    path("change-password/", ChangePasswordView.as_view(), name="auth-change-password"),
    path("password-reset/request/", PasswordResetRequestView.as_view(), name="auth-password-reset-request"),
    path("password-reset/confirm/", PasswordResetConfirmView.as_view(), name="auth-password-reset-confirm"),
    path("token/refresh/", TokenRefreshView.as_view(), name="token-refresh"),
    path("demo-ticket/", DemoTicketGenerateView.as_view(), name="auth-demo-ticket"),
    path("demo-consume/", DemoTicketConsumeView.as_view(), name="auth-demo-consume"),
]

# User management URL patterns — mounted at /api/users/ in root urls.py
user_list_create = UserViewSet.as_view({"get": "list", "post": "create"})
user_detail = UserViewSet.as_view({"get": "retrieve", "patch": "partial_update"})
user_grant_permission = UserViewSet.as_view({"post": "grant_permission"})
user_revoke_permission = UserViewSet.as_view({"delete": "revoke_permission"})
user_stats = UserViewSet.as_view({"get": "stats"})
user_tiers = UserViewSet.as_view({"get": "tiers"})
user_bulk_tier = UserViewSet.as_view({"post": "bulk_tier"})
user_toggle_tier_lock = UserViewSet.as_view({"post": "toggle_tier_lock"})
user_progression_history = UserViewSet.as_view({"get": "progression_history"})

users_urlpatterns = [
    path("", user_list_create, name="user-list-create"),
    path("stats/", user_stats, name="user-stats"),
    path("tiers/", user_tiers, name="user-tiers"),
    path("bulk-tier/", user_bulk_tier, name="user-bulk-tier"),
    path("<int:pk>/", user_detail, name="user-detail"),
    path("<int:pk>/toggle-tier-lock/", user_toggle_tier_lock, name="user-toggle-tier-lock"),
    path("<int:pk>/progression-history/", user_progression_history, name="user-progression-history"),
    path("<int:pk>/permissions/", user_grant_permission, name="user-grant-permission"),
    path(
        "<int:pk>/permissions/<str:capability>/",
        user_revoke_permission,
        name="user-revoke-permission",
    ),
]
