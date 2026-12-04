"""Role-scoped read queries. Views load records only through these, so record-level access lives in one place."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from django.contrib.auth import get_user_model
from django.db.models import Q, Sum

from leave.calendar import daterange, holidays_between, is_weekend, today
from leave.models import Holiday, LeaveBalance, LeaveRequest, LeaveType

User = get_user_model()
Status = LeaveRequest.Status
APPROVER_ROLES = (User.Role.MANAGER, User.Role.HR)


def _requests():
    return LeaveRequest.objects.select_related("employee", "employee__department", "leave_type", "decided_by")


def visible_requests(user):
    """HR sees everything; managers see their own and their direct reports'; employees see their own."""
    qs = _requests()
    if user.is_hr:
        return qs
    if user.is_manager:
        return qs.filter(Q(employee=user) | Q(employee__manager=user))
    return qs.filter(employee=user)


def own_requests(user):
    return _requests().filter(employee=user)


def _no_active_manager_q() -> Q:
    return (
        Q(employee__manager__isnull=True)
        | Q(employee__manager__is_active=False)
        | ~Q(employee__manager__role__in=APPROVER_ROLES)
    )


def decidable_q(user) -> Q:
    """Q for requests `user` may decide; mirrors services.can_decide."""
    if not user.is_active or user.role not in APPROVER_ROLES:
        return Q(pk__in=[])
    q = Q(employee__manager=user)
    if user.is_hr:
        q |= _no_active_manager_q()
    return q & ~Q(employee=user)


def pending_approvals(user):
    return _requests().filter(status=Status.PENDING).filter(decidable_q(user)).order_by("start_date", "created_at")


def reviewable_request(user, pk: int):
    """A request the user may open in the review screen (pending or already decided by them/their team)."""
    return _requests().filter(decidable_q(user) | Q(decided_by=user)).filter(pk=pk).first()


def team_members(manager):
    return User.objects.filter(manager=manager).select_related("department").order_by("first_name", "last_name")


def team_requests(manager):
    return _requests().filter(employee__manager=manager)


@dataclass
class BalanceRow:
    leave_type: LeaveType
    is_paid: bool
    allocated: int | None
    approved: int
    pending: int
    available: int | None


def balance_summary(user, year: int | None = None) -> list[BalanceRow]:
    year = year or today().year
    balances = {b.leave_type_id: b for b in LeaveBalance.objects.filter(user=user, year=year).select_related("leave_type")}
    types = {lt.pk: lt for lt in LeaveType.objects.filter(Q(is_active=True) | Q(pk__in=balances.keys()))}
    unpaid_totals = {
        (row["leave_type"], row["status"]): row["days"]
        for row in LeaveRequest.objects.filter(employee=user, year=year, is_paid=False, status__in=LeaveRequest.ACTIVE_STATUSES)
        .values("leave_type", "status")
        .annotate(days=Sum("working_days"))
    }
    rows = []
    for lt in sorted(types.values(), key=lambda t: (not t.is_paid, t.name)):
        b = balances.get(lt.pk)
        if b is not None:
            rows.append(BalanceRow(lt, True, b.allocated, b.used, b.reserved, b.available))
        elif not lt.is_paid:
            rows.append(
                BalanceRow(
                    lt,
                    False,
                    None,
                    unpaid_totals.get((lt.pk, Status.APPROVED), 0),
                    unpaid_totals.get((lt.pk, Status.PENDING), 0),
                    None,
                )
            )
        else:
            rows.append(BalanceRow(lt, True, 0, 0, 0, 0))
    return rows


def upcoming_holidays(limit: int = 5):
    return Holiday.objects.filter(date__gte=today())[:limit]


@dataclass
class AvailabilityDay:
    day: date
    working: bool
    holiday: str | None
    off: list = field(default_factory=list)  # list of (user, status_display)


def team_for(employee):
    """Colleagues whose availability matters for a request: same reporting manager, else same department."""
    if employee.manager_id:
        qs = User.objects.filter(manager_id=employee.manager_id)
    elif employee.department_id:
        qs = User.objects.filter(department_id=employee.department_id)
    else:
        qs = User.objects.none()
    return qs.filter(is_active=True).exclude(pk=employee.pk)


def team_availability(request: LeaveRequest) -> tuple[list[AvailabilityDay], int]:
    """Date-wise list of teammates on approved or pending leave during the request (report §3.3, §5)."""
    team = list(team_for(request.employee))
    hols = holidays_between(request.start_date, request.end_date)
    overlapping = list(
        LeaveRequest.objects.filter(
            employee__in=team,
            status__in=LeaveRequest.ACTIVE_STATUSES,
            start_date__lte=request.end_date,
            end_date__gte=request.start_date,
        ).select_related("employee", "leave_type")
    )
    days = []
    for d in daterange(request.start_date, request.end_date):
        working = not is_weekend(d) and d not in hols
        off = [
            (r.employee, r.get_status_display(), r.leave_type.name)
            for r in overlapping
            if r.start_date <= d <= r.end_date
        ] if working else []
        days.append(AvailabilityDay(d, working, hols.get(d), off))
    return days, len(team)


def on_leave_today():
    t = today()
    if is_weekend(t) or Holiday.objects.filter(date=t).exists():
        return _requests().none()
    return _requests().filter(status=Status.APPROVED, start_date__lte=t, end_date__gte=t, employee__is_active=True)
