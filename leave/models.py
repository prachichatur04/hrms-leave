from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower


class LeaveType(models.Model):
    name = models.CharField(max_length=60)
    code = models.CharField(max_length=10)
    annual_entitlement = models.PositiveSmallIntegerField(
        default=0, help_text="Working days allocated per leave year (paid types only)."
    )
    is_paid = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="uniq_leavetype_name_ci"),
            models.UniqueConstraint(Lower("code"), name="uniq_leavetype_code_ci"),
        ]

    def __str__(self) -> str:
        return self.name


class LeaveBalance(models.Model):
    """Paid-leave balance of one employee, for one leave type, in one leave year.

    available = allocated - used - reserved (computed, never stored).
    Only leave.services mutates these rows, always under a row lock.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="balances")
    leave_type = models.ForeignKey(LeaveType, on_delete=models.PROTECT, related_name="balances")
    year = models.PositiveSmallIntegerField()
    allocated = models.PositiveIntegerField(default=0)
    used = models.PositiveIntegerField(default=0)
    reserved = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["year", "id"]  # no joins: keeps SELECT ... FOR UPDATE on this table only
        constraints = [
            models.UniqueConstraint(fields=["user", "leave_type", "year"], name="uniq_balance_user_type_year"),
            models.CheckConstraint(
                condition=Q(allocated__gte=F("used") + F("reserved")), name="balance_not_overdrawn"
            ),
        ]

    @property
    def available(self) -> int:
        return self.allocated - self.used - self.reserved

    def __str__(self) -> str:
        return f"{self.user} · {self.leave_type} · {self.year}"


class BalanceAdjustment(models.Model):
    class Kind(models.TextChoices):
        INITIAL = "INITIAL", "Initial allocation"
        MANUAL = "MANUAL", "Manual adjustment"

    balance = models.ForeignKey(LeaveBalance, on_delete=models.PROTECT, related_name="adjustments")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    delta = models.IntegerField()
    allocated_after = models.PositiveIntegerField()
    reason = models.CharField(max_length=255)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class Holiday(models.Model):
    date = models.DateField(unique=True)
    name = models.CharField(max_length=100)

    class Meta:
        ordering = ["date"]

    def __str__(self) -> str:
        return f"{self.name} ({self.date:%d %b %Y})"


class LeaveRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        WITHDRAWN = "WITHDRAWN", "Withdrawn"
        CANCELLED = "CANCELLED", "Cancelled"

    ACTIVE_STATUSES = (Status.PENDING, Status.APPROVED)

    employee = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="leave_requests"
    )
    leave_type = models.ForeignKey(LeaveType, on_delete=models.PROTECT, related_name="requests")
    # Snapshot of leave_type.is_paid at submission: reclassifying a type never
    # changes how existing requests affect balances.
    is_paid = models.BooleanField()
    start_date = models.DateField()
    end_date = models.DateField()
    working_days = models.PositiveSmallIntegerField()
    year = models.PositiveSmallIntegerField()
    reason = models.TextField(max_length=1000)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_comment = models.TextField(blank=True, max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["employee", "status", "start_date", "end_date"])]
        constraints = [
            models.CheckConstraint(condition=Q(end_date__gte=F("start_date")), name="request_dates_ordered"),
            models.CheckConstraint(condition=Q(working_days__gt=0), name="request_positive_days"),
        ]

    def __str__(self) -> str:
        return f"{self.employee} · {self.leave_type} · {self.start_date}–{self.end_date}"

    @property
    def is_open(self) -> bool:
        return self.status in self.ACTIVE_STATUSES


class LeaveAction(models.Model):
    """Append-only history of every state transition."""

    class Action(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Submitted"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        WITHDRAWN = "WITHDRAWN", "Withdrawn"
        CANCELLED = "CANCELLED", "Cancelled"

    request = models.ForeignKey(LeaveRequest, on_delete=models.PROTECT, related_name="actions")
    action = models.CharField(max_length=10, choices=Action.choices)
    from_status = models.CharField(max_length=10, blank=True)
    to_status = models.CharField(max_length=10)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
