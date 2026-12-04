from django.urls import include, path

from accounts import views as account_views

urlpatterns = [
    path("healthz", account_views.healthz, name="healthz"),
    path("login/", account_views.EmailLoginView.as_view(), name="login"),
    path("logout/", account_views.logout_view, name="logout"),
    path("", account_views.home, name="home"),
    path("", include("leave.urls")),
]

handler403 = "accounts.views.forbidden"
handler404 = "accounts.views.not_found"
