"""Manager portal: approvals (also HR for direct reports and fallback), team overview."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect, render

from accounts.models import User
from leave import selectors, services
from leave.calendar import today
from leave.forms import DecisionForm
from leave.models import LeaveBalance, LeaveRequest
from leave.views.common import paginate, role_required

APPROVERS = (User.Role.MANAGER, User.Role.HR)


@role_required(*APPROVERS)
def approvals(request):
    pending = list(selectors.pending_approvals(request.user))
    for item in pending:
        item.is_fallback = item.employee.manager_id != request.user.pk
    return render(request, "team/approvals.html", {"pending": pending})


@role_required(*APPROVERS)
def review(request, pk):
    leave = selectors.reviewable_request(request.user, pk)
    if leave is None:
        raise Http404
    form = DecisionForm(request.POST or None)
    if request.method == "POST":
        approve = request.POST.get("decision") == "approve"
        if request.POST.get("decision") not in ("approve", "reject"):
            messages.error(request, "Choose Approve or Reject.")
        elif form.is_valid():
            try:
                services.decide(request.user, leave.pk, approve, form.cleaned_data["comment"])
            except services.LeaveError as err:
                if err.field == "comment":
                    form.add_error("comment", err.message)
                else:
                    messages.error(request, err.message)
                    return redirect("review", pk=leave.pk)
            except PermissionDenied:
                raise
            else:
                messages.success(
                    request, f"Request from {leave.employee.full_name} {'approved' if approve else 'rejected'}."
                )
                return redirect("approvals")
    balance = None
    if leave.is_paid:
        balance = LeaveBalance.objects.filter(
            user=leave.employee, leave_type=leave.leave_type, year=leave.year
        ).first()
    availability, team_size = selectors.team_availability(leave)
    return render(
        request,
        "team/review.html",
        {
            "leave": leave,
            "form": form,
            "balance": balance,
            "balances": selectors.balance_summary(leave.employee, leave.year),
            "availability": availability,
            "team_size": team_size,
            "actions": leave.actions.select_related("actor"),
            "can_decide": leave.status == LeaveRequest.Status.PENDING and services.can_decide(request.user, leave),
        },
    )


def _require_team(user):
    if user.role not in APPROVERS:
        raise PermissionDenied


def team_upcoming(request):
    _require_team(request.user)
    qs = selectors.team_requests(request.user).filter(
        status=LeaveRequest.Status.APPROVED, end_date__gte=today()
    ).order_by("start_date")
    return render(request, "team/upcoming.html", {"rows": qs, "today": today()})


def team_history(request):
    _require_team(request.user)
    qs = selectors.team_requests(request.user)
    status = request.GET.get("status", "")
    if status in LeaveRequest.Status.values:
        qs = qs.filter(status=status)
    employee = request.GET.get("employee", "")
    members = selectors.team_members(request.user)
    if employee.isdigit():
        qs = qs.filter(employee_id=int(employee))
    return render(
        request,
        "team/history.html",
        {
            "page": paginate(request, qs.order_by("-start_date")),
            "status": status,
            "employee": employee,
            "members": members,
            "statuses": LeaveRequest.Status.choices,
        },
    )
