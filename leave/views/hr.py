"""HR Administrator portal."""
import csv

from django.contrib import messages
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.models import Department, User
from leave import selectors, services
from leave.calendar import today
from leave.forms import (
    AdjustForm,
    AllocateForm,
    DepartmentForm,
    EmployeeForm,
    HolidayForm,
    LeaveTypeForm,
    RequestFilterForm,
)
from leave.models import Holiday, LeaveBalance, LeaveRequest, LeaveType
from leave.views.common import add_service_error, paginate, role_required

hr_only = role_required(User.Role.HR)


@hr_only
def dashboard(request):
    pending = LeaveRequest.objects.filter(status=LeaveRequest.Status.PENDING)
    on_leave = selectors.on_leave_today()
    return render(
        request,
        "hr/dashboard.html",
        {
            "active_employees": User.objects.filter(is_active=True).count(),
            "on_leave_today": on_leave,
            "pending_count": pending.count(),
            "pending_recent": selectors.visible_requests(request.user).filter(status=LeaveRequest.Status.PENDING).select_related("employee__manager").order_by("start_date")[:8],
            "today": today(),
        },
    )


# ----------------------------------------------------------------------------- employees


@hr_only
def employees(request):
    qs = User.objects.select_related("department", "manager")
    q = request.GET.get("q", "").strip()
    state = request.GET.get("state", "active")
    if q:
        qs = qs.filter(
            Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(email__icontains=q) | Q(employee_code__icontains=q)
        )
    if state == "active":
        qs = qs.filter(is_active=True)
    elif state == "inactive":
        qs = qs.filter(is_active=False)
    return render(request, "hr/employees.html", {"page": paginate(request, qs, 25), "q": q, "state": state})


def _employee_fields(form):
    data = dict(form.cleaned_data)
    password = data.pop("password", None)
    return data, password


@hr_only
def employee_create(request):
    form = EmployeeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        fields, password = _employee_fields(form)
        try:
            user = services.create_employee(request.user, password=password, **fields)
        except services.LeaveError as err:
            add_service_error(form, err)
        else:
            messages.success(request, f"{user.full_name} added. Current-year leave entitlements were allocated automatically.")
            return redirect("hr_employees")
    return render(request, "hr/employee_form.html", {"form": form, "is_new": True})


@hr_only
def employee_edit(request, pk):
    employee = get_object_or_404(User, pk=pk)
    form = EmployeeForm(request.POST or None, instance=employee)
    if request.method == "POST" and form.is_valid():
        fields, password = _employee_fields(form)
        try:
            services.update_employee(request.user, User.objects.get(pk=pk), password=password or None, **fields)
        except services.LeaveError as err:
            add_service_error(form, err)
        else:
            messages.success(request, "Employee updated.")
            return redirect("hr_employees")
    employee.refresh_from_db()
    return render(
        request,
        "hr/employee_form.html",
        {
            "form": form,
            "is_new": False,
            "employee": employee,
            "balances": selectors.balance_summary(employee, today().year),
        },
    )


@hr_only
@require_POST
def employee_toggle(request, pk):
    employee = get_object_or_404(User, pk=pk)
    try:
        services.set_active(request.user, employee, not employee.is_active)
    except services.LeaveError as err:
        messages.error(request, err.message)
    else:
        messages.success(request, f"{employee.full_name} {'deactivated' if employee.is_active else 'activated'}.")
    next_url = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        next_url = "hr_employees"
    return redirect(next_url)


# ----------------------------------------------------------------------------- departments


@hr_only
def departments(request):
    qs = Department.objects.annotate(headcount=Count("members", filter=Q(members__is_active=True)))
    return render(request, "hr/departments.html", {"departments": qs})


@hr_only
def department_form(request, pk=None):
    instance = get_object_or_404(Department, pk=pk) if pk else None
    form = DepartmentForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Department saved.")
        return redirect("hr_departments")
    return render(request, "hr/simple_form.html", {"form": form, "title": "Edit department" if pk else "New department", "back": "hr_departments"})


# ----------------------------------------------------------------------------- leave types


@hr_only
def leave_types(request):
    return render(request, "hr/leave_types.html", {"types": LeaveType.objects.all()})


@hr_only
def leave_type_form(request, pk=None):
    instance = get_object_or_404(LeaveType, pk=pk) if pk else None
    form = LeaveTypeForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(
            request,
            "Leave type saved. Entitlement or paid/unpaid changes apply to new allocations and new requests only.",
        )
        return redirect("hr_leave_types")
    return render(
        request,
        "hr/simple_form.html",
        {
            "form": form,
            "title": "Edit leave type" if pk else "New leave type",
            "back": "hr_leave_types",
            "note": "Changing the entitlement or paid/unpaid setting does not alter existing balances or past requests. "
            "Use Leave Balances → Allocate to create balances for a new paid type.",
        },
    )


@hr_only
@require_POST
def leave_type_toggle(request, pk):
    lt = get_object_or_404(LeaveType, pk=pk)
    lt.is_active = not lt.is_active
    lt.save(update_fields=["is_active"])
    messages.success(request, f"{lt.name} {'enabled' if lt.is_active else 'disabled'}.")
    return redirect("hr_leave_types")


# ----------------------------------------------------------------------------- balances


@hr_only
def balances(request):
    year_raw = request.GET.get("year", "")
    year = int(year_raw) if year_raw.isdigit() else today().year
    employee_id = request.GET.get("employee", "")
    qs = LeaveBalance.objects.filter(year=year).select_related("user", "leave_type", "user__department")
    if employee_id.isdigit():
        qs = qs.filter(user_id=int(employee_id))
    qs = qs.order_by("user__first_name", "user__last_name", "leave_type__name")
    return render(
        request,
        "hr/balances.html",
        {
            "page": paginate(request, qs, 30),
            "year": year,
            "employee_id": employee_id,
            "query": f"year={year}&employee={employee_id}",
            "employees": User.objects.order_by("first_name", "last_name"),
            "allocate_form": AllocateForm(initial={"year": year}),
        },
    )


@hr_only
@require_POST
def balance_allocate(request):
    form = AllocateForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Please choose a valid year.")
        return redirect("hr_balances")
    year = form.cleaned_data["year"]
    emp = form.cleaned_data["employee"]
    created, skipped = services.allocate(request.user, year, users=[emp] if emp else None)
    messages.success(request, f"Allocation for {year}: {created} balance(s) created, {skipped} already existed (unchanged).")
    return redirect(f"/hr/balances/?year={year}")


@hr_only
def balance_adjust(request, pk):
    balance = get_object_or_404(LeaveBalance.objects.select_related("user", "leave_type"), pk=pk)
    form = AdjustForm(request.POST or None, initial={"allocated": balance.allocated})
    if request.method == "POST" and form.is_valid():
        try:
            services.adjust_balance(request.user, pk, form.cleaned_data["allocated"], form.cleaned_data["reason"])
        except services.LeaveError as err:
            add_service_error(form, err)
        else:
            messages.success(request, "Allocation adjusted and recorded.")
            return redirect(f"/hr/balances/?year={balance.year}&employee={balance.user_id}")
    return render(
        request,
        "hr/balance_adjust.html",
        {"balance": balance, "form": form, "history": balance.adjustments.select_related("created_by")},
    )


# ----------------------------------------------------------------------------- holidays


@hr_only
def holidays(request):
    year_raw = request.GET.get("year", "")
    year = int(year_raw) if year_raw.isdigit() else today().year
    return render(
        request,
        "hr/holidays.html",
        {"holidays": Holiday.objects.filter(date__year=year), "year": year, "years": [year - 1, year, year + 1]},
    )


@hr_only
def holiday_form(request, pk=None):
    instance = get_object_or_404(Holiday, pk=pk) if pk else None
    form = HolidayForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        holiday = form.save()
        messages.success(request, "Holiday saved. Existing leave requests keep their original duration.")
        return redirect(f"/hr/holidays/?year={holiday.date.year}")
    return render(request, "hr/simple_form.html", {"form": form, "title": "Edit holiday" if pk else "New holiday", "back": "hr_holidays"})


@hr_only
@require_POST
def holiday_delete(request, pk):
    holiday = get_object_or_404(Holiday, pk=pk)
    year = holiday.date.year
    holiday.delete()
    messages.success(request, "Holiday removed.")
    return redirect(f"/hr/holidays/?year={year}")


# ----------------------------------------------------------------------------- records & CSV


def _filtered_records(request):
    form = RequestFilterForm(request.GET or None)
    qs = selectors.visible_requests(request.user).order_by("-start_date", "-id")
    if form.is_valid():
        data = form.cleaned_data
        if data.get("employee"):
            qs = qs.filter(employee=data["employee"])
        if data.get("leave_type"):
            qs = qs.filter(leave_type=data["leave_type"])
        if data.get("status"):
            qs = qs.filter(status=data["status"])
    return form, qs


@hr_only
def records(request):
    form, qs = _filtered_records(request)
    query = request.GET.copy()
    query.pop("page", None)
    return render(request, "hr/records.html", {"form": form, "page": paginate(request, qs, 25), "query": query.urlencode()})


def _csv_safe(value) -> str:
    """Neutralise spreadsheet formula injection."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


@hr_only
def records_csv(request):
    _, qs = _filtered_records(request)
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="leave-records-{stamp}.csv"'
    response.write("﻿")  # BOM so Excel opens UTF-8 correctly
    writer = csv.writer(response)
    writer.writerow(
        ["Employee code", "Employee", "Department", "Leave type", "Paid", "Start date", "End date",
         "Working days", "Status", "Reason", "Applied at", "Decided by", "Decided at", "Decision comment"]
    )
    for r in qs.iterator():
        writer.writerow(
            [_csv_safe(v) for v in (
                r.employee.employee_code,
                r.employee.full_name,
                r.employee.department.name if r.employee.department else "",
                r.leave_type.name,
                "Yes" if r.is_paid else "No",
                r.start_date.isoformat(),
                r.end_date.isoformat(),
                r.working_days,
                r.get_status_display(),
                r.reason,
                timezone.localtime(r.created_at).strftime("%Y-%m-%d %H:%M"),
                r.decided_by.full_name if r.decided_by else "",
                timezone.localtime(r.decided_at).strftime("%Y-%m-%d %H:%M") if r.decided_at else "",
                r.decision_comment,
            )]
        )
    return response
