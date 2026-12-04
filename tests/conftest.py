from datetime import date, timedelta
from itertools import count

import pytest

from accounts.models import Department, User
from leave import services
from leave.models import Holiday, LeaveType

_seq = count(1)


def next_weekday(d: date, n: int = 0) -> date:
    """The n-th weekday on/after d (n=0: d itself if a weekday)."""
    while d.weekday() >= 5:
        d += timedelta(days=1)
    for _ in range(n):
        d += timedelta(days=1)
        while d.weekday() >= 5:
            d += timedelta(days=1)
    return d


@pytest.fixture
def fixed_today(monkeypatch):
    """Freeze 'today' at Monday 2 March 2026 (well inside a leave year)."""
    day = date(2026, 3, 2)
    for target in ("leave.services.today", "leave.selectors.today", "leave.calendar.today", "leave.forms.today",
                   "leave.views.employee.today", "leave.views.team.today", "leave.views.hr.today"):
        monkeypatch.setattr(target, lambda: day, raising=False)
    return day


@pytest.fixture
def dept(db):
    return Department.objects.create(name="Engineering")


@pytest.fixture
def make_user(db, dept):
    def _make(role=User.Role.EMPLOYEE, manager=None, active=True, **extra):
        n = next(_seq)
        return User.objects.create_user(
            email=extra.pop("email", f"user{n}@test.local"),
            password="Test-pass-123",
            employee_code=f"T{n:04d}",
            first_name=extra.pop("first_name", f"User{n}"),
            last_name="Test",
            role=role,
            department=extra.pop("department", dept),
            manager=manager,
            is_active=active,
            **extra,
        )

    return _make


@pytest.fixture
def hr(make_user):
    return make_user(User.Role.HR)


@pytest.fixture
def manager(make_user, hr):
    return make_user(User.Role.MANAGER, manager=hr)


@pytest.fixture
def employee(make_user, manager):
    return make_user(User.Role.EMPLOYEE, manager=manager)


@pytest.fixture
def casual(db):
    return LeaveType.objects.create(name="Casual Leave", code="CL", annual_entitlement=5, is_paid=True)


@pytest.fixture
def unpaid(db):
    return LeaveType.objects.create(name="Unpaid Leave", code="UL", annual_entitlement=0, is_paid=False)


@pytest.fixture
def allocated(hr, casual, fixed_today):
    """Allocate current-year balances for every active user created so far (call after creating users)."""

    def _alloc(*users):
        services.allocate(hr, fixed_today.year, users=list(users) or None)

    return _alloc


@pytest.fixture
def holiday(db):
    def _h(d, name="Holiday"):
        return Holiday.objects.create(date=d, name=name)

    return _h


@pytest.fixture(autouse=True)
def _fast_hashing(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
