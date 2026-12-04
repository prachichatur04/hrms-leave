from django.urls import path

from leave.views import employee, hr, team

urlpatterns = [
    # Employee (all roles, personal leave)
    path("me/dashboard/", employee.dashboard, name="dashboard"),
    path("me/leave/new/", employee.apply, name="apply"),
    path("me/leave/preview/", employee.preview, name="preview"),
    path("me/leave/", employee.my_requests, name="my_requests"),
    path("me/leave/<int:pk>/", employee.request_detail, name="request_detail"),
    path("me/leave/<int:pk>/withdraw/", employee.withdraw, name="withdraw"),
    path("me/leave/<int:pk>/cancel/", employee.cancel, name="cancel"),
    # Manager / approver
    path("team/approvals/", team.approvals, name="approvals"),
    path("team/approvals/<int:pk>/", team.review, name="review"),
    path("team/upcoming/", team.team_upcoming, name="team_upcoming"),
    path("team/history/", team.team_history, name="team_history"),
    # HR
    path("hr/dashboard/", hr.dashboard, name="hr_dashboard"),
    path("hr/employees/", hr.employees, name="hr_employees"),
    path("hr/employees/new/", hr.employee_create, name="hr_employee_new"),
    path("hr/employees/<int:pk>/edit/", hr.employee_edit, name="hr_employee_edit"),
    path("hr/employees/<int:pk>/toggle-active/", hr.employee_toggle, name="hr_employee_toggle"),
    path("hr/departments/", hr.departments, name="hr_departments"),
    path("hr/departments/new/", hr.department_form, name="hr_department_new"),
    path("hr/departments/<int:pk>/edit/", hr.department_form, name="hr_department_edit"),
    path("hr/leave-types/", hr.leave_types, name="hr_leave_types"),
    path("hr/leave-types/new/", hr.leave_type_form, name="hr_leave_type_new"),
    path("hr/leave-types/<int:pk>/edit/", hr.leave_type_form, name="hr_leave_type_edit"),
    path("hr/leave-types/<int:pk>/toggle/", hr.leave_type_toggle, name="hr_leave_type_toggle"),
    path("hr/balances/", hr.balances, name="hr_balances"),
    path("hr/balances/allocate/", hr.balance_allocate, name="hr_balance_allocate"),
    path("hr/balances/<int:pk>/adjust/", hr.balance_adjust, name="hr_balance_adjust"),
    path("hr/holidays/", hr.holidays, name="hr_holidays"),
    path("hr/holidays/new/", hr.holiday_form, name="hr_holiday_new"),
    path("hr/holidays/<int:pk>/edit/", hr.holiday_form, name="hr_holiday_edit"),
    path("hr/holidays/<int:pk>/delete/", hr.holiday_delete, name="hr_holiday_delete"),
    path("hr/requests/", hr.records, name="hr_requests"),
    path("hr/requests/export.csv", hr.records_csv, name="hr_requests_csv"),
]
