"""Employee portal (also used by Managers and HR for their personal leave)."""
from datetime import date

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from leave import selectors, services
from leave.calendar import today
from leave.forms import ApplyForm
from leave.models import LeaveRequest
from leave.views.common import add_service_error, paginate


def dashboard(request):
    user = request.user
    current = today().year
    requested = request.GET.get("year", "")
    year = int(requested) if requested.isdigit() and int(requested) in (current, current + 1) else current
    return render(
        request,
        "leave/dashboard.html",
        {
            "year": year,
            "years": [current, current + 1],
            "balances": selectors.balance_summary(user, year),
            "recent": selectors.own_requests(user)[:5],
            "holidays": selectors.upcoming_holidays(),
        },
    )


def apply(request):
    form = ApplyForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            leave = services.apply_leave(
                request.user, data["leave_type"].pk, data["start_date"], data["end_date"], data["reason"]
            )
        except services.LeaveError as err:
            add_service_error(form, err)
        else:
            messages.success(
                request, f"Leave request submitted for {leave.working_days} working day(s). It is pending approval."
            )
            return redirect("request_detail", pk=leave.pk)
    return render(
        request,
        "leave/apply.html",
        {
            "form": form,
            "year": today().year,
            "balances": selectors.balance_summary(request.user, today().year),
            "next_balances": selectors.balance_summary(request.user, today().year + 1),
        },
    )


@require_GET
def preview(request):
    try:
        start = date.fromisoformat(request.GET.get("start", ""))
        end = date.fromisoformat(request.GET.get("end", ""))
    except ValueError:
        return JsonResponse({"error": "Invalid dates."}, status=400)
    if end < start:
        return JsonResponse({"error": "End date cannot be before the start date."}, status=400)
    if (end - start).days > 366:
        return JsonResponse({"error": "Date range is too long."}, status=400)
    result = services.preview(start, end)
    return JsonResponse(
        {
            "working_days": result.working_days,
            "holidays": [f"{name} ({d:%d %b})" for d, name in sorted(result.holidays.items())],
        }
    )


def my_requests(request):
    qs = selectors.own_requests(request.user)
    status = request.GET.get("status", "")
    if status in LeaveRequest.Status.values:
        qs = qs.filter(status=status)
    return render(
        request,
        "leave/my_requests.html",
        {
            "page": paginate(request, qs),
            "status": status,
            "query": f"status={status}" if status else "",
            "statuses": LeaveRequest.Status.choices,
            "today": today(),
        },
    )


def request_detail(request, pk):
    leave = selectors.visible_requests(request.user).filter(pk=pk).first()
    if leave is None:
        leave = selectors.reviewable_request(request.user, pk)
    if leave is None:
        raise Http404
    return render(
        request,
        "leave/request_detail.html",
        {
            "leave": leave,
            "actions": leave.actions.select_related("actor"),
            "is_owner": leave.employee_id == request.user.pk,
            "can_decide": leave.status == LeaveRequest.Status.PENDING and services.can_decide(request.user, leave),
            "today": today(),
        },
    )


def _owner_action(request, pk, action, success):
    if not selectors.own_requests(request.user).filter(pk=pk).exists():
        raise Http404
    try:
        action(request.user, pk)
    except services.LeaveError as err:
        messages.error(request, err.message)
    except PermissionDenied:
        raise
    else:
        messages.success(request, success)
    return redirect("request_detail", pk=pk)


@require_POST
def withdraw(request, pk):
    return _owner_action(request, pk, services.withdraw, "Request withdrawn. Any reserved balance has been released.")


@require_POST
def cancel(request, pk):
    return _owner_action(request, pk, services.cancel, "Leave cancelled. Your balance has been restored.")
