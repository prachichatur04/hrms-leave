from functools import wraps

from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator

from leave.services import LeaveError


def role_required(*roles):
    """403 unless the logged-in user has one of `roles`."""

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if request.user.role not in roles:
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


def add_service_error(form, err: LeaveError) -> None:
    field = err.field if err.field in form.fields else None
    form.add_error(field, err.message)


def paginate(request, queryset, per_page=20):
    return Paginator(queryset, per_page).get_page(request.GET.get("page"))
