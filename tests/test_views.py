"""HTTP-level tests: auth, rate limiting, portals, authorization matrix, CSV."""
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.urls import reverse

from accounts.models import User
from leave import services
from leave.models import LeaveBalance, LeaveRequest, LeaveType

S = LeaveRequest.Status
PW = "Test-pass-123"


def login(client, user):
    client.force_login(user, backend="django.contrib.auth.backends.ModelBackend")
    return client


@pytest.fixture
def world(make_user, hr, manager, employee, casual, unpaid, allocated, fixed_today):
    """hr → manager → employee, plus an outsider team and a pending request."""
    other_manager = make_user(User.Role.MANAGER, manager=hr)
    outsider = make_user(User.Role.EMPLOYEE, manager=other_manager)
    allocated(employee, outsider, manager, hr)
    start = fixed_today + timedelta(days=7)
    pending = services.apply_leave(employee, casual.pk, start, start + timedelta(days=1), "Trip")
    other = services.apply_leave(outsider, casual.pk, start, start, "Other")
    return dict(hr=hr, manager=manager, employee=employee, other_manager=other_manager, outsider=outsider,
                pending=pending, other=other, casual=casual, unpaid=unpaid, start=start)


# ----------------------------------------------------------------------------- authentication


class TestAuth:
    def test_login_required_everywhere(self, client, db):
        for name in ("dashboard", "apply", "approvals", "hr_dashboard", "hr_requests_csv"):
            resp = client.get(reverse(name))
            assert resp.status_code == 302 and resp.url.startswith("/login/")

    def test_healthz_public(self, client, db):
        assert client.get("/healthz").content == b"ok"

    def test_login_logout_and_role_redirect(self, client, employee, hr):
        resp = client.post(reverse("login"), {"username": employee.email.upper(), "password": PW})
        assert resp.status_code == 302
        assert client.get(reverse("home")).url == reverse("dashboard")
        assert client.post(reverse("logout")).status_code == 302
        assert client.get(reverse("dashboard")).status_code == 302
        client.post(reverse("login"), {"username": hr.email, "password": PW})
        assert client.get(reverse("home")).url == reverse("hr_dashboard")

    def test_logout_requires_post(self, client, employee):
        login(client, employee)
        assert client.get(reverse("logout")).status_code == 405

    def test_deactivated_cannot_login_and_session_ends(self, client, employee):
        login(client, employee)
        assert client.get(reverse("dashboard")).status_code == 200
        employee.is_active = False
        employee.save()
        assert client.get(reverse("dashboard")).status_code == 302  # session no longer valid
        resp = client.post(reverse("login"), {"username": employee.email, "password": PW})
        assert resp.status_code == 200 and b"Incorrect email or password" in resp.content

    def test_rate_limit_locks_after_five_failures(self, client, employee):
        for _ in range(4):
            resp = client.post(reverse("login"), {"username": employee.email, "password": "wrong"})
            assert resp.status_code == 200
        resp = client.post(reverse("login"), {"username": employee.email, "password": "wrong"})
        assert resp.status_code == 429 and b"Too many failed sign-in attempts" in resp.content
        # Even the right password is refused while locked out.
        resp = client.post(reverse("login"), {"username": employee.email, "password": PW})
        assert resp.status_code == 429

    def test_successful_login_resets_failures(self, client, employee):
        for _ in range(4):
            client.post(reverse("login"), {"username": employee.email, "password": "wrong"})
        assert client.post(reverse("login"), {"username": employee.email, "password": PW}).status_code == 302
        client.post(reverse("logout"))
        for _ in range(4):
            assert client.post(reverse("login"), {"username": employee.email, "password": "wrong"}).status_code == 200


# ----------------------------------------------------------------------------- employee portal


class TestEmployeePortal:
    def test_dashboard_shows_profile_balances_holidays(self, client, world, holiday, fixed_today):
        holiday(fixed_today + timedelta(days=20), "Founders Day")
        resp = login(client, world["employee"]).get(reverse("dashboard"))
        body = resp.content.decode()
        assert resp.status_code == 200
        assert world["manager"].full_name in body and "Engineering" in body
        assert "Founders Day" in body and "Casual Leave" in body
        bal = resp.context["balances"][0]
        assert (bal.allocated, bal.approved, bal.pending, bal.available) == (5, 0, 2, 3)

    def test_apply_flow_and_validation_errors(self, client, world):
        c = login(client, world["employee"])
        start = world["start"] + timedelta(days=7)
        resp = c.post(reverse("apply"), {"leave_type": world["casual"].pk, "start_date": start, "end_date": start, "reason": "Doctor"})
        assert resp.status_code == 302
        resp = c.post(reverse("apply"), {"leave_type": world["casual"].pk, "start_date": start, "end_date": start, "reason": "Again"})
        assert resp.status_code == 200 and b"already have a pending request" in resp.content
        resp = c.post(reverse("apply"), {"leave_type": world["casual"].pk, "start_date": start, "end_date": start - timedelta(days=2), "reason": "x"})
        assert b"End date cannot be before" in resp.content

    def test_preview_endpoint(self, client, world, holiday):
        start = world["start"]
        holiday(start, "Test Holiday")
        resp = login(client, world["employee"]).get(reverse("preview"), {"start": start, "end": start + timedelta(days=2)})
        data = resp.json()
        assert data["working_days"] == 2 and "Test Holiday" in data["holidays"][0]
        assert login(client, world["employee"]).get(reverse("preview"), {"start": "bad", "end": "x"}).status_code == 400

    def test_history_filter_and_detail(self, client, world):
        c = login(client, world["employee"])
        services.withdraw(world["employee"], world["pending"].pk)
        resp = c.get(reverse("my_requests"), {"status": "WITHDRAWN"})
        assert list(resp.context["page"].object_list) == [LeaveRequest.objects.get(pk=world["pending"].pk)]
        assert c.get(reverse("my_requests"), {"status": "APPROVED"}).context["page"].paginator.count == 0
        resp = c.get(reverse("request_detail", args=[world["pending"].pk]))
        assert b"Withdrawn" in resp.content

    def test_rejection_reason_visible_to_employee(self, client, world):
        services.decide(world["manager"], world["pending"].pk, False, "Release week")
        resp = login(client, world["employee"]).get(reverse("request_detail", args=[world["pending"].pk]))
        assert b"Rejection reason" in resp.content and b"Release week" in resp.content

    def test_withdraw_and_cancel_via_http(self, client, world):
        c = login(client, world["employee"])
        assert c.post(reverse("withdraw", args=[world["pending"].pk])).status_code == 302
        bal = LeaveBalance.objects.get(user=world["employee"], leave_type=world["casual"])
        assert bal.reserved == 0
        r = services.apply_leave(world["employee"], world["casual"].pk, world["start"], world["start"], "x")
        services.decide(world["manager"], r.pk, True)
        c.post(reverse("cancel", args=[r.pk]))
        assert LeaveRequest.objects.get(pk=r.pk).status == S.CANCELLED
        bal.refresh_from_db()
        assert bal.used == 0

    def test_withdraw_requires_post(self, client, world):
        assert login(client, world["employee"]).get(reverse("withdraw", args=[world["pending"].pk])).status_code == 405


# ----------------------------------------------------------------------------- manager portal


class TestManagerPortal:
    def test_queue_review_and_approve(self, client, world):
        c = login(client, world["manager"])
        resp = c.get(reverse("approvals"))
        assert [r.pk for r in resp.context["pending"]] == [world["pending"].pk]
        resp = c.get(reverse("review", args=[world["pending"].pk]))
        assert resp.status_code == 200 and b"Team availability" in resp.content and b"Trip" in resp.content
        resp = c.post(reverse("review", args=[world["pending"].pk]), {"decision": "approve", "comment": "Enjoy"})
        assert resp.status_code == 302
        assert LeaveRequest.objects.get(pk=world["pending"].pk).status == S.APPROVED

    def test_reject_needs_comment(self, client, world):
        c = login(client, world["manager"])
        resp = c.post(reverse("review", args=[world["pending"].pk]), {"decision": "reject", "comment": ""})
        assert resp.status_code == 200 and b"reason is required" in resp.content
        assert LeaveRequest.objects.get(pk=world["pending"].pk).status == S.PENDING

    def test_team_availability_lists_colleague(self, client, world, make_user):
        peer = make_user(User.Role.EMPLOYEE, manager=world["manager"])
        services.allocate(world["hr"], world["start"].year, users=[peer])
        services.apply_leave(peer, world["casual"].pk, world["start"], world["start"], "Peer off")
        resp = login(client, world["manager"]).get(reverse("review", args=[world["pending"].pk]))
        first_day = resp.context["availability"][0]
        assert [p.pk for p, _, _ in first_day.off] == [peer.pk]

    def test_upcoming_and_history(self, client, world):
        services.decide(world["manager"], world["pending"].pk, True)
        c = login(client, world["manager"])
        assert [r.pk for r in c.get(reverse("team_upcoming")).context["rows"]] == [world["pending"].pk]
        hist = c.get(reverse("team_history")).context["page"].object_list
        assert [r.pk for r in hist] == [world["pending"].pk]  # outsider's request not included

    def test_manager_applies_personal_leave(self, client, world):
        c = login(client, world["manager"])
        start = world["start"] + timedelta(days=14)
        resp = c.post(reverse("apply"), {"leave_type": world["casual"].pk, "start_date": start, "end_date": start, "reason": "Personal"})
        assert resp.status_code == 302
        r = LeaveRequest.objects.get(employee=world["manager"])
        assert r.pk in [x.pk for x in login(client, world["hr"]).get(reverse("approvals")).context["pending"]]


# ----------------------------------------------------------------------------- authorization matrix


class TestAuthorization:
    HR_PAGES = ["hr_dashboard", "hr_employees", "hr_employee_new", "hr_departments", "hr_department_new",
                "hr_leave_types", "hr_leave_type_new", "hr_balances", "hr_holidays", "hr_holiday_new",
                "hr_requests", "hr_requests_csv"]

    @pytest.mark.parametrize("role", ["employee", "manager"])
    def test_non_hr_forbidden_from_hr_pages(self, client, world, role):
        c = login(client, world[role])
        for name in self.HR_PAGES:
            assert c.get(reverse(name)).status_code == 403, name
        assert c.post(reverse("hr_employee_toggle", args=[world["outsider"].pk])).status_code == 403
        assert c.post(reverse("hr_balance_allocate"), {"year": 2026}).status_code == 403

    def test_hr_can_open_all_hr_pages(self, client, world):
        c = login(client, world["hr"])
        for name in self.HR_PAGES:
            assert c.get(reverse(name)).status_code == 200, name

    def test_employee_forbidden_from_approvals(self, client, world):
        c = login(client, world["employee"])
        assert c.get(reverse("approvals")).status_code == 403
        assert c.post(reverse("review", args=[world["pending"].pk]), {"decision": "approve"}).status_code == 403
        assert c.get(reverse("team_upcoming")).status_code == 403

    def test_id_tampering_other_employees_request(self, client, world):
        c = login(client, world["employee"])
        other = world["other"].pk
        assert c.get(reverse("request_detail", args=[other])).status_code == 404
        assert c.post(reverse("withdraw", args=[other])).status_code == 404
        assert c.post(reverse("cancel", args=[other])).status_code == 404
        assert LeaveRequest.objects.get(pk=other).status == S.PENDING

    def test_manager_cannot_review_other_team(self, client, world):
        c = login(client, world["manager"])
        assert c.get(reverse("review", args=[world["other"].pk])).status_code == 404
        assert c.post(reverse("review", args=[world["other"].pk]), {"decision": "approve"}).status_code == 404
        assert c.get(reverse("request_detail", args=[world["other"].pk])).status_code == 404

    def test_hr_cannot_decide_when_active_manager_exists(self, client, world, make_user):
        hr2 = make_user(User.Role.HR)
        c = login(client, hr2)
        assert world["pending"].pk not in [r.pk for r in c.get(reverse("approvals")).context["pending"]]
        assert c.post(reverse("review", args=[world["pending"].pk]), {"decision": "approve"}).status_code == 404

    def test_hr_fallback_queue_after_manager_deactivated(self, client, world):
        c = login(client, world["hr"])
        c.post(reverse("hr_employee_toggle", args=[world["other_manager"].pk]))
        queue = [r.pk for r in c.get(reverse("approvals")).context["pending"]]
        assert world["other"].pk in queue and world["pending"].pk not in queue
        resp = c.post(reverse("review", args=[world["other"].pk]), {"decision": "approve", "comment": ""})
        assert resp.status_code == 302 and LeaveRequest.objects.get(pk=world["other"].pk).status == S.APPROVED

    def test_hr_approves_direct_report_via_http(self, client, world):
        r = services.apply_leave(world["manager"], world["casual"].pk, world["start"], world["start"], "x")
        c = login(client, world["hr"])
        assert c.post(reverse("review", args=[r.pk]), {"decision": "approve"}).status_code == 302
        assert LeaveRequest.objects.get(pk=r.pk).status == S.APPROVED


# ----------------------------------------------------------------------------- HR portal


class TestHRPortal:
    def test_dashboard_kpis(self, client, world, fixed_today):
        r = services.apply_leave(world["outsider"], world["casual"].pk, fixed_today, fixed_today, "today")
        services.withdraw(world["outsider"], world["other"].pk)
        services.decide(world["other_manager"], r.pk, True)
        ctx = login(client, world["hr"]).get(reverse("hr_dashboard")).context
        assert ctx["active_employees"] == User.objects.filter(is_active=True).count()
        assert [x.employee_id for x in ctx["on_leave_today"]] == [world["outsider"].pk]
        assert ctx["pending_count"] == 1

    def test_create_employee_auto_allocates(self, client, world, dept):
        c = login(client, world["hr"])
        resp = c.post(reverse("hr_employee_new"), {
            "first_name": "New", "last_name": "Hire", "email": "NEW@test.local", "employee_code": "N900",
            "designation": "Analyst", "department": dept.pk, "role": "EMPLOYEE", "manager": world["manager"].pk,
            "password": "Welcome-2026!",
        })
        assert resp.status_code == 302
        u = User.objects.get(email="new@test.local")
        assert LeaveBalance.objects.get(user=u, leave_type=world["casual"]).allocated == 5
        assert c.post(reverse("login"), {}) and u.check_password("Welcome-2026!")

    def test_create_employee_requires_password_and_unique_email(self, client, world, dept):
        c = login(client, world["hr"])
        resp = c.post(reverse("hr_employee_new"), {
            "first_name": "A", "last_name": "B", "email": world["employee"].email, "employee_code": "N901",
            "department": dept.pk, "role": "EMPLOYEE",
        })
        assert resp.status_code == 200
        assert "email" in resp.context["form"].errors and "password" in resp.context["form"].errors

    def test_edit_assigns_manager_and_role(self, client, world, dept):
        c = login(client, world["hr"])
        e = world["outsider"]
        resp = c.post(reverse("hr_employee_edit", args=[e.pk]), {
            "first_name": e.first_name, "last_name": e.last_name, "email": e.email, "employee_code": e.employee_code,
            "designation": "Lead", "department": dept.pk, "role": "MANAGER", "manager": world["hr"].pk, "password": "",
        })
        assert resp.status_code == 302
        e.refresh_from_db()
        assert (e.role, e.manager_id, e.designation) == ("MANAGER", world["hr"].pk, "Lead")
        assert e.check_password(PW)  # blank password keeps the old one

    def test_last_hr_guard_via_http(self, client, world):
        c = login(client, world["hr"])
        hr = world["hr"]
        resp = c.post(reverse("hr_employee_edit", args=[hr.pk]), {
            "first_name": hr.first_name, "last_name": hr.last_name, "email": hr.email, "employee_code": hr.employee_code,
            "department": hr.department_id, "role": "MANAGER", "password": "",
        })
        assert resp.status_code == 200 and b"last active HR Administrator" in resp.content
        hr.refresh_from_db()
        assert hr.role == "HR"

    def test_toggle_active(self, client, world):
        c = login(client, world["hr"])
        c.post(reverse("hr_employee_toggle", args=[world["employee"].pk]))
        world["employee"].refresh_from_db()
        assert not world["employee"].is_active
        c.post(reverse("hr_employee_toggle", args=[world["employee"].pk]))
        world["employee"].refresh_from_db()
        assert world["employee"].is_active

    def test_departments_crud(self, client, world):
        c = login(client, world["hr"])
        assert c.post(reverse("hr_department_new"), {"name": "Finance", "is_active": "on"}).status_code == 302
        resp = c.post(reverse("hr_department_new"), {"name": "finance"})
        assert resp.status_code == 200 and b"already exists" in resp.content

    def test_leave_type_create_toggle_and_reclassify(self, client, world):
        c = login(client, world["hr"])
        assert c.post(reverse("hr_leave_type_new"), {"name": "Comp Off", "code": "co", "annual_entitlement": 3, "is_paid": "on", "is_active": "on"}).status_code == 302
        lt = LeaveType.objects.get(code="CO")
        c.post(reverse("hr_leave_type_toggle", args=[lt.pk]))
        lt.refresh_from_db()
        assert not lt.is_active
        cas = world["casual"]
        c.post(reverse("hr_leave_type_edit", args=[cas.pk]), {"name": cas.name, "code": cas.code, "annual_entitlement": 9, "is_active": "on"})
        cas.refresh_from_db()
        assert not cas.is_paid and cas.annual_entitlement == 9
        assert LeaveRequest.objects.get(pk=world["pending"].pk).is_paid  # history untouched
        assert LeaveBalance.objects.get(user=world["employee"], leave_type=cas).allocated == 5

    def test_allocate_and_adjust(self, client, world):
        c = login(client, world["hr"])
        resp = c.post(reverse("hr_balance_allocate"), {"year": 2027, "employee": ""})
        assert resp.status_code == 302
        assert LeaveBalance.objects.filter(year=2027).count() == User.objects.filter(is_active=True).count()
        b = LeaveBalance.objects.get(user=world["employee"], leave_type=world["casual"], year=2026)
        resp = c.post(reverse("hr_balance_adjust", args=[b.pk]), {"allocated": 1, "reason": "x"})
        assert resp.status_code == 200 and b"cannot be below 2" in resp.content
        assert c.post(reverse("hr_balance_adjust", args=[b.pk]), {"allocated": 7, "reason": "Bonus days"}).status_code == 302
        b.refresh_from_db()
        assert b.allocated == 7 and b.adjustments.filter(reason="Bonus days").exists()

    def test_holidays_crud(self, client, world, fixed_today):
        c = login(client, world["hr"])
        d = fixed_today + timedelta(days=30)
        assert c.post(reverse("hr_holiday_new"), {"date": d, "name": "Festival"}).status_code == 302
        from leave.models import Holiday

        h = Holiday.objects.get(date=d)
        c.post(reverse("hr_holiday_edit", args=[h.pk]), {"date": d, "name": "Big Festival"})
        assert Holiday.objects.get(pk=h.pk).name == "Big Festival"
        resp = c.post(reverse("hr_holiday_new"), {"date": d, "name": "Dup"})
        assert resp.status_code == 200
        c.post(reverse("hr_holiday_delete", args=[h.pk]))
        assert not Holiday.objects.filter(pk=h.pk).exists()

    def test_records_filters(self, client, world):
        c = login(client, world["hr"])
        page = c.get(reverse("hr_requests"), {"employee": world["outsider"].pk}).context["page"]
        assert [r.pk for r in page.object_list] == [world["other"].pk]
        assert c.get(reverse("hr_requests"), {"status": "APPROVED"}).context["page"].paginator.count == 0
        assert c.get(reverse("hr_requests"), {"leave_type": world["unpaid"].pk}).context["page"].paginator.count == 0

    def test_csv_export_filtered_and_injection_safe(self, client, world):
        LeaveRequest.objects.filter(pk=world["pending"].pk).update(reason="=HYPERLINK(\"http://x\")")
        c = login(client, world["hr"])
        resp = c.get(reverse("hr_requests_csv"), {"employee": world["employee"].pk})
        assert resp["Content-Type"].startswith("text/csv")
        assert "attachment" in resp["Content-Disposition"]
        text = resp.content.decode("utf-8-sig")
        lines = text.strip().splitlines()
        assert lines[0].startswith("Employee code,Employee,Department")
        assert len(lines) == 2 and world["employee"].employee_code in lines[1]
        assert "'=HYPERLINK" in lines[1]


# ----------------------------------------------------------------------------- seed


def test_seed_demo_runs_and_is_idempotent(db, monkeypatch):
    monkeypatch.setenv("DEMO_PASSWORD", "Seed-pass-123")
    call_command("seed_demo", "--if-empty")
    call_command("seed_demo", "--if-empty")
    assert User.objects.count() == 12
    assert set(LeaveRequest.objects.values_list("status", flat=True)) >= {"PENDING", "APPROVED", "REJECTED", "WITHDRAWN", "CANCELLED"}
    for b in LeaveBalance.objects.all():
        assert b.used + b.reserved <= b.allocated
    assert User.objects.get(email="hr@example.com").check_password("Seed-pass-123")


class TestHardening:
    def test_toggle_next_rejects_external_redirect(self, client, world):
        c = login(client, world["hr"])
        resp = c.post(reverse("hr_employee_toggle", args=[world["outsider"].pk]), {"next": "https://evil.example/"})
        assert resp.status_code == 302 and resp.url == reverse("hr_employees")
        resp = c.post(reverse("hr_employee_toggle", args=[world["outsider"].pk]), {"next": "/hr/employees/?state=all"})
        assert resp.url == "/hr/employees/?state=all"

    def test_dashboard_next_year_tab(self, client, world, hr):
        services.allocate(hr, 2027, users=[world["employee"]])
        c = login(client, world["employee"])
        assert c.get(reverse("dashboard"), {"year": 2027}).context["year"] == 2027
        assert c.get(reverse("dashboard"), {"year": 1999}).context["year"] == 2026

    def test_csrf_enforced_on_posts(self, world):
        from django.test import Client

        c = Client(enforce_csrf_checks=True)
        login(c, world["employee"])
        assert c.post(reverse("withdraw", args=[world["pending"].pk])).status_code == 403
        assert LeaveRequest.objects.get(pk=world["pending"].pk).status == S.PENDING

    def test_unknown_request_404_and_friendly_page(self, client, world):
        resp = login(client, world["employee"]).get(reverse("request_detail", args=[999999]))
        assert resp.status_code == 404
