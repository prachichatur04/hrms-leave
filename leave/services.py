"""The leave engine: the only code that changes requests, balances and HR-sensitive user fields.

Concurrency rules (PLAN.md §5.7):
* Every operation runs in one transaction.
* Lock order is fixed: employee row OR request row first, the balance row LAST.
  No code waits for another lock while holding a balance lock, so lock cycles cannot form.
* User rows are locked with FOR NO KEY UPDATE (no_key=True). A plain FOR UPDATE would conflict
  with the FOR KEY SHARE locks Postgres takes when other transactions insert rows referencing
  that user (e.g. LeaveAction.actor), which deadlocked in the Postgres concurrency tests.
* State and balances are re-read after locking; nothing read before the lock is trusted.
* DB CHECK constraints (balance_not_overdrawn, ...) are the final backstop.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from leave.calendar import today, working_days
from leave.models import BalanceAdjustment, LeaveAction, LeaveBalance, LeaveRequest, LeaveType

User = get_user_model()
Status = LeaveRequest.Status


class LeaveError(Exception):
    """A business-rule violation, shown to the user as-is."""

    def __init__(self, message: str, field: str | None = None):
        super().__init__(message)
        self.message = message
        self.field = field


# --------------------------------------------------------------------------- authorization


def can_decide(actor, request: LeaveRequest) -> bool:
    """Single-level approval with HR fallback (report §3.3, §3.4, §5).

    * The requester never decides their own request.
    * The requester's reporting manager decides (Managers, and HR admins for their own direct reports).
    * Any HR admin decides when the requester has no active reporting manager.
    """
    if not actor.is_active or actor.pk == request.employee_id:
        return False
    employee = request.employee
    if employee.has_active_manager:
        return employee.manager_id == actor.pk
    return actor.is_active and actor.is_hr


def _lock_request(request_id: int) -> LeaveRequest:
    try:
        return LeaveRequest.objects.select_for_update(of=("self",)).order_by().get(pk=request_id)
    except LeaveRequest.DoesNotExist as exc:
        raise LeaveError("Leave request not found.") from exc


def _lock_balance(user_id: int, leave_type_id: int, year: int) -> LeaveBalance | None:
    return (
        LeaveBalance.objects.select_for_update(of=("self",))
        .filter(user_id=user_id, leave_type_id=leave_type_id, year=year)
        .order_by()
        .first()
    )


def _log(request: LeaveRequest, action: str, from_status: str, actor, comment: str = "") -> None:
    LeaveAction.objects.create(
        request=request,
        action=action,
        from_status=from_status,
        to_status=request.status,
        actor=actor,
        comment=comment,
    )


# --------------------------------------------------------------------------- apply


@dataclass
class Preview:
    working_days: int
    holidays: dict[date, str]


def validate_dates(start: date | None, end: date | None) -> None:
    if not start or not end:
        raise LeaveError("Start and end dates are required.")
    if end < start:
        raise LeaveError("End date cannot be before the start date.", "end_date")
    if start < today():
        raise LeaveError("Leave cannot start in the past.", "start_date")
    if start.year != end.year:
        raise LeaveError(
            "Leave cannot span two leave years (January–December). Please submit two requests.",
            "end_date",
        )


def apply_leave(employee, leave_type_id: int, start: date, end: date, reason: str) -> LeaveRequest:
    reason = (reason or "").strip()
    if not reason:
        raise LeaveError("Please give a reason.", "reason")
    validate_dates(start, end)

    with transaction.atomic():
        # Lock 1: the employee row serializes this employee's submissions.
        emp = User.objects.select_for_update(no_key=True).order_by().get(pk=employee.pk)
        if not emp.is_active:
            raise PermissionDenied("Account is deactivated.")
        try:
            leave_type = LeaveType.objects.get(pk=leave_type_id)
        except LeaveType.DoesNotExist as exc:
            raise LeaveError("Choose a valid leave type.", "leave_type") from exc
        if not leave_type.is_active:
            raise LeaveError("This leave type is not currently available.", "leave_type")

        clashes = LeaveRequest.objects.filter(
            employee=emp,
            status__in=LeaveRequest.ACTIVE_STATUSES,
            start_date__lte=end,
            end_date__gte=start,
        )
        for clash in clashes:
            if clash.leave_type_id == leave_type.pk and clash.start_date == start and clash.end_date == end:
                raise LeaveError(
                    f"You already have a {clash.get_status_display().lower()} request for these dates."
                )
        clash = clashes.first()
        if clash:
            raise LeaveError(
                f"These dates overlap your {clash.get_status_display().lower()} {clash.leave_type} "
                f"request ({clash.start_date:%d %b} – {clash.end_date:%d %b %Y})."
            )

        days = working_days(start, end)
        if days == 0:
            raise LeaveError("The selected dates contain no working days (weekends and holidays are excluded).")

        year = start.year
        if leave_type.is_paid:
            # Lock 2 (last): the balance row.
            balance = _lock_balance(emp.pk, leave_type.pk, year)
            if balance is None:
                raise LeaveError(f"You have no {leave_type} allocation for {year}. Please contact HR.")
            if balance.available < days:
                raise LeaveError(
                    f"Insufficient {leave_type} balance: {days} day(s) requested, {balance.available} available."
                )
            balance.reserved += days
            balance.save(update_fields=["reserved"])

        request = LeaveRequest.objects.create(
            employee=emp,
            leave_type=leave_type,
            is_paid=leave_type.is_paid,
            start_date=start,
            end_date=end,
            working_days=days,
            year=year,
            reason=reason,
            status=Status.PENDING,
        )
        _log(request, LeaveAction.Action.SUBMITTED, "", emp)
        return request


# --------------------------------------------------------------------------- decisions


def decide(actor, request_id: int, approve: bool, comment: str = "") -> LeaveRequest:
    comment = (comment or "").strip()
    if not approve and not comment:
        raise LeaveError("A reason is required to reject a request.", "comment")

    with transaction.atomic():
        request = _lock_request(request_id)  # lock 1
        actor = User.objects.get(pk=actor.pk)  # fresh role/active state
        if not can_decide(actor, request):
            raise PermissionDenied("You are not authorized to decide this request.")
        if request.status != Status.PENDING:
            raise LeaveError(f"This request is already {request.get_status_display().lower()}.")

        if request.is_paid:
            balance = _lock_balance(request.employee_id, request.leave_type_id, request.year)  # lock 2
            if balance is None:  # pragma: no cover - would indicate data corruption
                raise LeaveError("Balance record missing for this request. Please contact HR.")
            balance.reserved -= request.working_days
            if approve:
                balance.used += request.working_days
            balance.save(update_fields=["reserved", "used"])

        previous = request.status
        request.status = Status.APPROVED if approve else Status.REJECTED
        request.decided_by = actor
        request.decided_at = timezone.now()
        request.decision_comment = comment
        request.save(update_fields=["status", "decided_by", "decided_at", "decision_comment", "updated_at"])
        _log(request, LeaveAction.Action.APPROVED if approve else LeaveAction.Action.REJECTED, previous, actor, comment)
        return request


def withdraw(actor, request_id: int) -> LeaveRequest:
    with transaction.atomic():
        request = _lock_request(request_id)
        if request.employee_id != actor.pk:
            raise PermissionDenied("Only the employee can withdraw their request.")
        if request.status != Status.PENDING:
            raise LeaveError("Only pending requests can be withdrawn.")
        if request.is_paid:
            balance = _lock_balance(request.employee_id, request.leave_type_id, request.year)
            balance.reserved -= request.working_days
            balance.save(update_fields=["reserved"])
        previous = request.status
        request.status = Status.WITHDRAWN
        request.save(update_fields=["status", "updated_at"])
        _log(request, LeaveAction.Action.WITHDRAWN, previous, actor)
        return request


def cancel(actor, request_id: int) -> LeaveRequest:
    with transaction.atomic():
        request = _lock_request(request_id)
        if request.employee_id != actor.pk:
            raise PermissionDenied("Only the employee can cancel their leave.")
        if request.status != Status.APPROVED:
            raise LeaveError("Only approved leave can be cancelled.")
        if today() >= request.start_date:
            raise LeaveError("Approved leave can only be cancelled before its start date.")
        if request.is_paid:
            balance = _lock_balance(request.employee_id, request.leave_type_id, request.year)
            balance.used -= request.working_days
            balance.save(update_fields=["used"])
        previous = request.status
        request.status = Status.CANCELLED
        request.save(update_fields=["status", "updated_at"])
        _log(request, LeaveAction.Action.CANCELLED, previous, actor)
        return request


def preview(start: date, end: date) -> Preview:
    from leave.calendar import count_working_days, holidays_between

    hols = holidays_between(start, end)
    return Preview(count_working_days(start, end, set(hols)), hols)


# --------------------------------------------------------------------------- balances


def allocate(actor, year: int, users=None) -> tuple[int, int]:
    """Create missing balances (full entitlement) for active paid types. Idempotent.

    Returns (created, skipped).
    """
    types = list(LeaveType.objects.filter(is_active=True, is_paid=True))
    if users is None:
        users = User.objects.filter(is_active=True)
    created = skipped = 0
    with transaction.atomic():
        for user in users:
            for lt in types:
                balance, was_created = LeaveBalance.objects.get_or_create(
                    user=user, leave_type=lt, year=year, defaults={"allocated": lt.annual_entitlement}
                )
                if was_created:
                    created += 1
                    BalanceAdjustment.objects.create(
                        balance=balance,
                        kind=BalanceAdjustment.Kind.INITIAL,
                        delta=lt.annual_entitlement,
                        allocated_after=lt.annual_entitlement,
                        reason=f"Initial {year} allocation",
                        created_by=actor,
                    )
                else:
                    skipped += 1
    return created, skipped


def adjust_balance(actor, balance_id: int, new_allocated: int, reason: str) -> LeaveBalance:
    reason = (reason or "").strip()
    if not reason:
        raise LeaveError("A reason is required for manual adjustments.", "reason")
    if new_allocated is None or new_allocated < 0:
        raise LeaveError("Allocation must be zero or more.", "allocated")
    with transaction.atomic():
        balance = LeaveBalance.objects.select_for_update(of=("self",)).order_by().get(pk=balance_id)
        floor = balance.used + balance.reserved
        if new_allocated < floor:
            raise LeaveError(
                f"Allocation cannot be below {floor} day(s) already approved or pending.", "allocated"
            )
        delta = new_allocated - balance.allocated
        if delta == 0:
            raise LeaveError("The new allocation is the same as the current one.", "allocated")
        balance.allocated = new_allocated
        balance.save(update_fields=["allocated"])
        BalanceAdjustment.objects.create(
            balance=balance,
            kind=BalanceAdjustment.Kind.MANUAL,
            delta=delta,
            allocated_after=new_allocated,
            reason=reason,
            created_by=actor,
        )
        return balance


# --------------------------------------------------------------------------- employees


def validate_manager(user, manager) -> None:
    """Manager must be an active Manager/HR, not the user, and must not create a reporting cycle."""
    if manager is None:
        return
    if user.pk and manager.pk == user.pk:
        raise LeaveError("An employee cannot report to themselves.", "manager")
    if not manager.can_approve:
        raise LeaveError("The reporting manager must be an active Manager or HR Administrator.", "manager")
    seen = set()
    node = manager
    while node is not None and node.pk not in seen:
        if user.pk and node.manager_id == user.pk:
            raise LeaveError("This assignment would create a reporting cycle.", "manager")
        seen.add(node.pk)
        node = node.manager


def _lock_active_hr() -> list[int]:
    """Lock every active HR row in primary-key order (a consistent order prevents deadlocks)."""
    return list(
        User.objects.select_for_update(no_key=True)
        .filter(is_active=True, role=User.Role.HR)
        .order_by("pk")
        .values_list("pk", flat=True)
    )


def _guard_last_hr(user, new_role: str, new_active: bool) -> None:
    """Refuse changes that would leave the organization without an active HR admin."""
    was_active_hr = user.is_active and user.role == User.Role.HR
    stays_active_hr = new_active and new_role == User.Role.HR
    if was_active_hr and not stays_active_hr:
        # Lock all active HR rows so two parallel demotions can't both pass.
        active_hr = _lock_active_hr()
        if len([pk for pk in active_hr if pk != user.pk]) == 0:
            raise LeaveError("This is the last active HR Administrator; at least one must remain.", "role")


def create_employee(actor, *, password: str, **fields):
    """Create an employee and allocate the current year's paid entitlements automatically."""
    with transaction.atomic():
        user = User(**fields)
        validate_manager(user, user.manager)
        user.email = User.objects.normalize_email(user.email).lower()
        user.set_password(password)
        user.save()
        allocate(actor, today().year, users=[user])
        return user


def update_employee(actor, user, *, password: str | None = None, **fields):
    with transaction.atomic():
        # Lock order for user changes: the active-HR set (pk order) first, then the target row.
        if User.objects.filter(pk=user.pk, role=User.Role.HR).exists():
            _lock_active_hr()
        current = User.objects.select_for_update(no_key=True).order_by().get(pk=user.pk)
        new_role = fields.get("role", current.role)
        new_active = fields.get("is_active", current.is_active)
        if current.pk == actor.pk and not new_active:
            raise LeaveError("You cannot deactivate your own account.", "is_active")
        _guard_last_hr(current, new_role, new_active)
        for key, value in fields.items():
            setattr(current, key, value)
        validate_manager(current, current.manager)
        if "email" in fields:
            current.email = User.objects.normalize_email(current.email).lower()
        if password:
            current.set_password(password)
        current.save()
        return current


def set_active(actor, user, active: bool):
    return update_employee(actor, user, is_active=active)
