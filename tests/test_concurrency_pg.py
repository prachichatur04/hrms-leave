"""Concurrency tests against a real PostgreSQL (row locks are no-ops on SQLite).

Run with:  scripts/pgtest.sh   (starts a throwaway local Postgres and runs `pytest -m postgres`)
"""
import threading
from datetime import timedelta

import pytest
from django.db import connection, connections

from leave import services
from leave.models import LeaveBalance, LeaveRequest
from leave.services import LeaveError

from .conftest import next_weekday

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.django_db(transaction=True),
]

S = LeaveRequest.Status
THREADS = 8


@pytest.fixture(autouse=True)
def _require_postgres():
    if connection.vendor != "postgresql":
        pytest.skip("needs PostgreSQL (run scripts/pgtest.sh)")


def run_parallel(fns):
    """Run callables simultaneously in threads (own DB connection each). Returns (successes, errors)."""
    barrier = threading.Barrier(len(fns))
    results, errors = [], []
    lock = threading.Lock()

    def worker(fn):
        try:
            barrier.wait()
            out = fn()
            with lock:
                results.append(out)
        except Exception as exc:  # noqa: BLE001 - collected for assertions
            with lock:
                errors.append(exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker, args=(fn,)) for fn in fns]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    return results, errors


def assert_balance_consistent(user, lt, year):
    b = LeaveBalance.objects.get(user=user, leave_type=lt, year=year)
    reqs = LeaveRequest.objects.filter(employee=user, leave_type=lt, year=year, is_paid=True)
    pending = sum(r.working_days for r in reqs if r.status == S.PENDING)
    approved = sum(r.working_days for r in reqs if r.status == S.APPROVED)
    assert (b.reserved, b.used) == (pending, approved)
    assert b.used + b.reserved <= b.allocated
    return b


def test_parallel_identical_submissions_create_exactly_one(employee, casual, allocated, fixed_today):
    allocated(employee)
    day = next_weekday(fixed_today + timedelta(days=7))
    ok, errs = run_parallel([lambda: services.apply_leave(employee, casual.pk, day, day, "x")] * THREADS)
    assert len(ok) == 1
    assert len(errs) == THREADS - 1 and all(isinstance(e, LeaveError) for e in errs)
    assert LeaveRequest.objects.filter(employee=employee).count() == 1
    assert_balance_consistent(employee, casual, day.year)


def test_parallel_overlapping_submissions_create_exactly_one(employee, casual, unpaid, allocated, fixed_today):
    allocated(employee)
    start = next_weekday(fixed_today + timedelta(days=7))
    fns = [
        (lambda i=i: services.apply_leave(employee, (casual if i % 2 else unpaid).pk, start, start + timedelta(days=i % 3), "x"))
        for i in range(THREADS)
    ]
    ok, errs = run_parallel(fns)
    assert len(ok) == 1, errs
    assert all(isinstance(e, LeaveError) for e in errs)
    assert_balance_consistent(employee, casual, start.year)


def test_parallel_submissions_never_overdraw_balance(employee, casual, allocated, fixed_today):
    allocated(employee)  # 5 days allocated
    days = [next_weekday(fixed_today + timedelta(days=7), n) for n in range(THREADS)]  # 8 distinct single days
    ok, errs = run_parallel([(lambda d=d: services.apply_leave(employee, casual.pk, d, d, "x")) for d in days])
    assert len(ok) == 5 and len(errs) == THREADS - 5
    assert all("Insufficient" in e.message for e in errs)
    b = assert_balance_consistent(employee, casual, days[0].year)
    assert b.reserved == 5 and b.available == 0


def test_parallel_approvals_deduct_once(employee, manager, casual, allocated, fixed_today):
    allocated(employee)
    start = next_weekday(fixed_today + timedelta(days=7))
    r = services.apply_leave(employee, casual.pk, start, next_weekday(start, 2), "x")  # 3 days
    ok, errs = run_parallel([lambda: services.decide(manager, r.pk, True, "")] * THREADS)
    assert len(ok) == 1 and len(errs) == THREADS - 1
    b = assert_balance_consistent(employee, casual, start.year)
    assert (b.used, b.reserved) == (3, 0)
    assert r.actions.filter(action="APPROVED").count() == 1


def test_approve_vs_withdraw_race_single_transition(employee, manager, casual, allocated, fixed_today):
    allocated(employee)
    for i in range(5):  # repeat the race a few times
        day = next_weekday(fixed_today + timedelta(days=7), i)
        r = services.apply_leave(employee, casual.pk, day, day, "x")
        fns = [lambda: services.decide(manager, r.pk, True, ""), lambda: services.withdraw(employee, r.pk)] * 4
        ok, errs = run_parallel(fns)
        assert len(ok) == 1
        r.refresh_from_db()
        assert r.status in (S.APPROVED, S.WITHDRAWN)
        assert r.actions.exclude(action="SUBMITTED").count() == 1
        assert_balance_consistent(employee, casual, day.year)


def test_mixed_operations_keep_balance_invariant(employee, manager, hr, casual, allocated, fixed_today):
    """Submissions, approvals, rejections, withdrawals and an HR adjustment all at once."""
    allocated(employee)
    bal = LeaveBalance.objects.get(user=employee, leave_type=casual)
    services.adjust_balance(hr, bal.pk, 20, "Top-up for test")
    base = next_weekday(fixed_today + timedelta(days=7))
    existing = [services.apply_leave(employee, casual.pk, next_weekday(base, i), next_weekday(base, i), "x") for i in range(4)]
    new_days = [next_weekday(base, 10 + i) for i in range(4)]
    fns = [
        lambda: services.decide(manager, existing[0].pk, True, ""),
        lambda: services.decide(manager, existing[1].pk, False, "no"),
        lambda: services.withdraw(employee, existing[2].pk),
        lambda: services.decide(manager, existing[3].pk, True, ""),
        lambda: services.adjust_balance(hr, bal.pk, 25, "Another top-up"),
    ] + [(lambda d=d: services.apply_leave(employee, casual.pk, d, d, "x")) for d in new_days]
    ok, errs = run_parallel(fns)
    assert not errs, errs
    b = assert_balance_consistent(employee, casual, base.year)
    assert b.allocated == 25 and b.used == 2 and b.reserved == 4


def test_parallel_last_hr_demotions_leave_one_hr(make_user, hr):
    from accounts.models import User

    hr2 = make_user(User.Role.HR)
    actor = make_user(User.Role.MANAGER)
    ok, errs = run_parallel([
        lambda: services.set_active(actor, User.objects.get(pk=hr.pk), False),
        lambda: services.set_active(actor, User.objects.get(pk=hr2.pk), False),
    ])
    assert len(ok) == 1 and len(errs) == 1
    assert User.objects.filter(role=User.Role.HR, is_active=True).count() == 1
