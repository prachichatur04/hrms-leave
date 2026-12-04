from django.conf import settings
from django.shortcuts import redirect
from django.urls import reverse

PUBLIC_PATHS = ("/login/", "/healthz", "/static/")


class LoginRequiredMiddleware:
    """Every page requires login except the login page, health check and static files."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.user.is_authenticated and not request.path.startswith(PUBLIC_PATHS):
            return redirect(f"{reverse(settings.LOGIN_URL)}?next={request.path}")
        return self.get_response(request)
