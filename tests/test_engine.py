"""Leave engine unit tests: calendar, apply, decide, withdraw, cancel, balances, employees."""
from datetime import date, timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction

from accounts.models import User
from leave import services
from leave.calendar import count_working_days
from leave.models import BalanceAdjustment, LeaveAction, LeaveBalance, LeaveRequest
from leave.services import LeaveError

S = LeaveRequest.Status
MON = date(2026, 3, 2)  # fixed_today


def bal(user, lt, year=2026):
    return LeaveBalance.objects.get(user=user, leave_type=lt, year=year)


# ----------------------------------------------------------------------------- calendar


class TestWorkingDays:
    def test_weekdays_only(self):
        assert count_working_days(date(2026, 3, 2), date(2026, 3, 8), set()) == 5  # Mon..Sun

    def test_excludes_holidays(self):
        assert count_working_days(date(2026, 3, 2), date(2026, 3, 6), {date(2026, 3, 4)}) == 4

    def test_weekend_only_is_zero(self):
        assert count_working_days(date(2026, 3, 7), date(2026, 3, 8), set()) == 0

    def test_single_day_and_month_span(self):
        assert count_working_days(date(2026, 3, 2), date(2026, 3, 2), set()) == 1
        assert count_working_days(date(2026, 3, 30), date(2026, 4, 3), set()) == 5

    def test_reversed_range_is_zero(self):
        assert count_working_days(date(2026, 3, 5), date(2026, 3, 2), set()) == 0


# ----------------------------------------------------------------------------- apply


class TestApply:
    def test_reserves_paid_balance_and_logs(self, employee, casual, allocated):
        allocated(employee)
        r = services.apply_leave(employee, casual.pk, MON, MON + timedelta(days=4), "Trip")
        assert r.status == S.PENDING and r.working_days == 5 and r.is_paid
        b = bal(employee, casual)
        assert (b.allocated, b.used, b.reserved, b.available) == (5, 0, 5, 0)
        assert r.actions.get().action == LeaveAction.Action.SUBMITTED

    def test_holiday_excluded_from_duration(self, employee, casual, allocated, holiday):
        allocated(employee)
        holiday(MON + timedelta(days=1))
        r = services.apply_leave(employee, casual.pk, MON, MON + timedelta(days=2), "x")
        assert r.working_days == 2

    def test_exact_balance_allowed_one_over_rejected(self, employee, casual, allocated):
        allocated(employee)
        with pytest.raises(LeaveError, match="Insufficient"):
            services.apply_leave(employee, casual.pk, MON, MON + timedelta(days=7), "x")  # 6 days
        services.apply_leave(employee, casual.pk, MON, MON + timedelta(days=4), "x")  # 5 days ok

    def test_pending_reservations_count_against_balance(self, employee, casual, allocated):
        allocated(employee)
        services.apply_leave(employee, casual.pk, MON, MON + timedelta(days=2), "x")  # 3 reserved
        with pytest.raises(LeaveError, match="2 available"):
            services.apply_leave(employee, casual.pk, MON + timedelta(days=7), MON + timedelta(days=9), "x")

    def test_unpaid_needs_no_balance(self, employee, unpaid, fixed_today):
        r = services.apply_leave(employee, unpaid.pk, MON, MON + timedelta(days=9), "x")
        assert r.working_days == 8 and not r.is_paid
        assert not LeaveBalance.objects.filter(user=employee).exists()

    def test_no_allocation_is_rejected(self, employee, casual, fixed_today):
        with pytest.raises(LeaveError, match="no Casual Leave allocation"):
            services.apply_leave(employee, casual.pk, MON, MON, "x")

    @pytest.mark.parametrize(
        "start,end,msg",
        [
            (MON - timedelta(days=1), MON, "past"),
            (MON + timedelta(days=3), MON, "before the start"),
            (date(2026, 3, 7), date(2026, 3, 8), "no working days"),
            (date(2026, 12, 30), date(2027, 1, 2), "two leave years"),
        ],
    )
    def test_invalid_dates(self, employee, casual, allocated, start, end, msg):
        allocated(employee)
        with pytest.raises(LeaveError, match=msg):
            services.apply_leave(employee, casual.pk, start, end, "x")

    def test_start_today_allowed(self, employee, casual, allocated):
        allocated(employee)
        assert services.apply_leave(employee, casual.pk, MON, MON, "x").start_date == MON

    def test_reason_required(self, employee, casual, allocated):
        allocated(employee)
        with pytest.raises(LeaveError, match="reason"):
            services.apply_leave(employee, casual.pk, MON, MON, "   ")

    def test_disabled_type_rejected(self, employee, casual, allocated):
        allocated(employee)
        casual.is_active = False
        casual.save()
        with pytest.raises(LeaveError, match="not currently available"):
            services.apply_leave(employee, casual.pk, MON, MON, "x")

    def test_duplicate_and_overlap(self, employee, casual, unpaid, allocated):
        allocated(employee)
        services.apply_leave(employee, casual.pk, MON, MON + timedelta(days=1), "x")
        with pytest.raises(LeaveError, match="already have a pending request"):
            services.apply_leave(employee, casual.pk, MON, MON + timedelta(days=1), "x")
        with pytest.raises(LeaveError, match="overlap"):
            services.apply_leave(employee, unpaid.pk, MON + timedelta(days=1), MON + timedelta(days=3), "x")

    def test_withdrawn_dates_can_be_reused(self, employee, casual, allocated):
        allocated(employee)
        r = services.apply_leave(employee, casual.pk, MON, MON, "x")
        services.withdraw(employee, r.pk)
        services.apply_leave(employee, casual.pk, MON, MON, "x")

    def test_deactivated_employee_cannot_apply(self, employee, casual, allocated):
        allocated(employee)
        employee.is_active = False
        employee.save()
        with pytest.raises(PermissionDenied):
            services.apply_leave(employee, casual.pk, MON, MON, "x")


# ----------------------------------------------------------------------------- decide


class TestDecide:
    @pytest.fixture
    def pending(self, employee, casual, allocated):
        allocated(employee)
        return services.apply_leave(employee, casual.pk, MON + timedelta(days=7), MON + timedelta(days=8), "x")

    def test_approve_converts_reservation(self, pending, manager, employee, casual):
        r = services.decide(manager, pending.pk, True, "ok")
        assert r.status == S.APPROVED and r.decided_by == manager
        b = bal(employee, casual)
        assert (b.used, b.reserved, b.available) == (2, 0, 3)

    def test_reject_requires_reason_and_releases(self, pending, manager, employee, casual):
        with pytest.raises(LeaveError, match="reason is required"):
            services.decide(manager, pending.pk, False, "")
        r = services.decide(manager, pending.pk, False, "Busy week")
        assert r.status == S.REJECTED and r.decision_comment == "Busy week"
        b = bal(employee, casual)
        assert (b.used, b.reserved) == (0, 0)

    def test_double_decision_refused_no_double_deduction(self, pending, manager, employee, casual):
        services.decide(manager, pending.pk, True)
        with pytest.raises(LeaveError, match="already approved"):
            services.decide(manager, pending.pk, True)
        assert bal(employee, casual).used == 2

    def test_approve_after_withdraw_refused(self, pending, manager, employee):
        services.withdraw(employee, pending.pk)
        with pytest.raises(LeaveError, match="already withdrawn"):
            services.decide(manager, pending.pk, True)

    def test_unrelated_manager_cannot_decide(self, pending, make_user, hr):
        other = make_user(User.Role.MANAGER, manager=hr)
        with pytest.raises(PermissionDenied):
            services.decide(other, pending.pk, True)

    def test_hr_cannot_override_active_manager(self, pending, make_user):
        other_hr = make_user(User.Role.HR)
        with pytest.raises(PermissionDenied):
            services.decide(other_hr, pending.pk, True)

    def test_hr_fallback_when_manager_deactivated(self, pending, manager, make_user):
        manager.is_active = False
        manager.save()
        other_hr = make_user(User.Role.HR)
        assert services.decide(other_hr, pending.pk, True).status == S.APPROVED

    def test_hr_fallback_when_manager_demoted_to_employee(self, pending, manager, make_user):
        manager.role = User.Role.EMPLOYEE
        manager.save()
        with pytest.raises(PermissionDenied):
            services.decide(manager, pending.pk, True)
        assert services.decide(make_user(User.Role.HR), pending.pk, True).status == S.APPROVED

    def test_hr_approves_own_direct_report(self, hr, manager, casual, allocated):
        allocated(manager)
        r = services.apply_leave(manager, casual.pk, MON, MON, "x")  # manager reports to hr
        assert services.decide(hr, r.pk, True).status == S.APPROVED

    def test_no_self_approval_hr_without_manager(self, hr, make_user, casual, allocated):
        allocated(hr)
        r = services.apply_leave(hr, casual.pk, MON, MON, "x")
        with pytest.raises(PermissionDenied):
            services.decide(hr, r.pk, True)
        assert services.decide(make_user(User.Role.HR), r.pk, True).status == S.APPROVED

    def test_employee_cannot_decide(self, pending, make_user, manager):
        peer = make_user(manager=manager)
        with pytest.raises(PermissionDenied):
            services.decide(peer, pending.pk, True)

    def test_disabled_type_pending_can_still_be_decided(self, pending, manager, casual):
        casual.is_active = False
        casual.save()
        assert services.decide(manager, pending.pk, True).status == S.APPROVED


# ----------------------------------------------------------------------------- withdraw / cancel


class TestWithdrawCancel:
    def test_withdraw_only_pending_only_owner(self, employee, manager, casual, allocated):
        allocated(employee)
        r = services.apply_leave(employee, casual.pk, MON + timedelta(days=7), MON + timedelta(days=7), "x")
        with pytest.raises(PermissionDenied):
            services.withdraw(manager, r.pk)
        services.withdraw(employee, r.pk)
        assert bal(employee, casual).reserved == 0
        with pytest.raises(LeaveError, match="Only pending"):
            services.withdraw(employee, r.pk)

    def test_cancel_before_start_restores_balance(self, employee, manager, casual, allocated):
        allocated(employee)
        r = services.apply_leave(employee, casual.pk, MON + timedelta(days=7), MON + timedelta(days=8), "x")
        with pytest.raises(LeaveError, match="Only approved"):
            services.cancel(employee, r.pk)
        services.decide(manager, r.pk, True)
        services.cancel(employee, r.pk)
        b = bal(employee, casual)
        assert (b.used, b.reserved, b.available) == (0, 0, 5)
        assert LeaveRequest.objects.get(pk=r.pk).status == S.CANCELLED

    def test_cannot_cancel_on_start_date(self, employee, manager, casual, allocated):
        allocated(employee)
        r = services.apply_leave(employee, casual.pk, MON, MON, "x")
        services.decide(manager, r.pk, True)
        with pytest.raises(LeaveError, match="before its start date"):
            services.cancel(employee, r.pk)

    def test_unpaid_flows_do_not_touch_balances(self, employee, manager, unpaid, fixed_today):
        r = services.apply_leave(employee, unpaid.pk, MON + timedelta(days=7), MON + timedelta(days=7), "x")
        services.decide(manager, r.pk, True)
        services.cancel(employee, r.pk)
        assert not LeaveBalance.objects.filter(user=employee).exists()


# ----------------------------------------------------------------------------- paid/unpaid snapshot


class TestPaidSnapshot:
    def test_reclassifying_type_keeps_inflight_balance_effects(self, employee, manager, casual, allocated):
        allocated(employee)
        r = services.apply_leave(employee, casual.pk, MON + timedelta(days=7), MON + timedelta(days=8), "x")
        casual.is_paid = False
        casual.save()
        services.decide(manager, r.pk, True)  # still uses the paid snapshot
        b = bal(employee, casual)
        assert (b.used, b.reserved) == (2, 0)
        assert LeaveRequest.objects.get(pk=r.pk).is_paid is True

    def test_historical_rows_unchanged_and_new_requests_use_new_class(self, employee, manager, casual, allocated):
        allocated(employee)
        old = services.apply_leave(employee, casual.pk, MON, MON, "x")
        services.decide(manager, old.pk, True)
        casual.is_paid = False
        casual.save()
        new = services.apply_leave(employee, casual.pk, MON + timedelta(days=7), MON + timedelta(days=20), "x")
        assert new.is_paid is False  # no balance needed now
        assert LeaveRequest.objects.get(pk=old.pk).is_paid is True
        assert bal(employee, casual).used == 1


# ----------------------------------------------------------------------------- balances


class TestBalances:
    def test_allocate_idempotent_with_audit(self, employee, hr, casual, unpaid, fixed_today):
        created, skipped = services.allocate(hr, 2026, users=[employee])
        assert (created, skipped) == (1, 0)  # unpaid types get no balance
        assert services.allocate(hr, 2026, users=[employee]) == (0, 1)
        assert BalanceAdjustment.objects.get(balance__user=employee).kind == "INITIAL"

    def test_adjust_requires_reason_and_floor(self, employee, manager, hr, casual, allocated):
        allocated(employee)
        r = services.apply_leave(employee, casual.pk, MON, MON + timedelta(days=2), "x")
        services.decide(manager, r.pk, True)  # used 3
        b = bal(employee, casual)
        with pytest.raises(LeaveError, match="reason"):
            services.adjust_balance(hr, b.pk, 8, "")
        with pytest.raises(LeaveError, match="below 3"):
            services.adjust_balance(hr, b.pk, 2, "Correction")
        services.adjust_balance(hr, b.pk, 8, "Carry-over approved by CEO")
        b.refresh_from_db()
        assert b.allocated == 8
        adj = b.adjustments.filter(kind="MANUAL").get()
        assert (adj.delta, adj.allocated_after, adj.created_by) == (3, 8, hr)

    def test_db_check_blocks_overdraw(self, employee, casual, allocated):
        allocated(employee)
        b = bal(employee, casual)
        b.used = 6
        with pytest.raises(IntegrityError), transaction.atomic():
            b.save()


# ----------------------------------------------------------------------------- employees


class TestEmployees:
    def test_create_auto_allocates_current_year(self, hr, dept, casual, unpaid, fixed_today):
        user = services.create_employee(
            hr, password="Strong-pass-99", email="New@Test.Local", employee_code="N1", first_name="N",
            last_name="E", role=User.Role.EMPLOYEE, department=dept, manager=hr,
        )
        assert user.email == "new@test.local"
        assert user.check_password("Strong-pass-99")
        assert bal(user, casual).allocated == 5
        assert not LeaveBalance.objects.filter(user=user, leave_type=unpaid).exists()

    def test_last_active_hr_cannot_be_deactivated_or_demoted(self, hr, make_user):
        actor = make_user(User.Role.MANAGER)  # any actor; guard is about the org state
        with pytest.raises(LeaveError, match="last active HR"):
            services.set_active(actor, hr, False)
        with pytest.raises(LeaveError, match="last active HR"):
            services.update_employee(actor, hr, role=User.Role.MANAGER)
        hr.refresh_from_db()
        assert hr.is_active and hr.is_hr

    def test_hr_can_be_changed_when_another_active_hr_exists(self, hr, make_user):
        hr2 = make_user(User.Role.HR)
        services.update_employee(hr2, hr, role=User.Role.MANAGER)
        hr.refresh_from_db()
        assert hr.role == User.Role.MANAGER
        with pytest.raises(LeaveError, match="last active HR"):
            services.set_active(make_user(), hr2, False)

    def test_inactive_hr_does_not_count(self, hr, make_user):
        make_user(User.Role.HR, active=False)
        with pytest.raises(LeaveError, match="last active HR"):
            services.set_active(make_user(), hr, False)

    def test_cannot_deactivate_self(self, hr, make_user):
        make_user(User.Role.HR)
        with pytest.raises(LeaveError, match="your own"):
            services.set_active(hr, hr, False)

    def test_manager_validation(self, hr, manager, employee, make_user):
        sub_manager = make_user(User.Role.MANAGER, manager=manager)
        with pytest.raises(LeaveError, match="cycle"):
            services.update_employee(hr, manager, manager=sub_manager)
        plain = make_user()
        with pytest.raises(LeaveError, match="active Manager or HR"):
            services.update_employee(hr, employee, manager=plain)
        with pytest.raises(LeaveError, match="themselves"):
            services.update_employee(hr, manager, manager=User.objects.get(pk=manager.pk))
