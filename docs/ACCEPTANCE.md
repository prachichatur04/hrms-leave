# Acceptance checklist

This maps every committed item in *HRMS – Leave Management System: Feature Scope & Deliverables* to how it was verified.
**Automated** = test in `tests/` (✅ = passing on SQLite and PostgreSQL 16). **Local** = checked by hand in a browser against the local server. **Live** = checked on the public Render URL (§ at the end).

| ID | Requirement (report §) | Automated evidence | Local |
|---|---|---|---|
| AUTH-1 | Secure login and logout (3.1) | `TestAuth::test_login_logout_and_role_redirect`, `test_logout_requires_post`, `TestHardening::test_csrf_enforced_on_posts`; rate limiting `test_rate_limit_locks_after_five_failures`, `test_successful_login_resets_failures` ✅ | ✅ |
| AUTH-2 | Dedicated dashboards per role (3.1) | `test_login_logout_and_role_redirect` (HR → HR dashboard, others → My Dashboard) ✅ | ✅ |
| AUTH-3 | Role-based access (3.1) | `TestAuthorization` (HR pages 403 for non-HR, approvals 403 for employees, ID tampering 404, cross-team 404) ✅ | ✅ |
| AUTH-4 | Deactivated accounts restricted (3.1) | `test_deactivated_cannot_login_and_session_ends`, `TestApply::test_deactivated_employee_cannot_apply` ✅ | |
| EMP-1 | Personal info, department, reporting manager (3.2) | `TestEmployeePortal::test_dashboard_shows_profile_balances_holidays` ✅ | ✅ |
| EMP-2 | Allocated / approved / pending / available by type (3.2) | same test (asserts 5/0/2/3) ✅ | ✅ |
| EMP-3 | Recent requests and upcoming holidays (3.2) | same test ✅ | ✅ |
| EMP-4 | Apply with type, dates, reason (3.2) | `test_apply_flow_and_validation_errors` ✅ | ✅ |
| EMP-5 | Duration excludes weekends and holidays (3.2, 4) | `TestWorkingDays::*`, `TestApply::test_holiday_excluded_from_duration`, `test_preview_endpoint` ✅ | ✅ (preview showed "5 working days · excludes Christmas Day") |
| EMP-6 | Balance validation; no duplicate, overlapping or invalid requests (3.2, 4) | `TestApply::test_exact_balance_allowed_one_over_rejected`, `test_pending_reservations_count_against_balance`, `test_duplicate_and_overlap`, `test_invalid_dates[*]`, `test_reason_required`, `test_disabled_type_rejected`, `test_no_allocation_is_rejected` ✅ | |
| EMP-7 | Pending / Approved / Rejected / Withdrawn / Cancelled (3.2) | `TestDecide`, `TestWithdrawCancel`; seed covers every status (`test_seed_demo_runs_and_is_idempotent`) ✅ | ✅ |
| EMP-8 | History filtered by status (3.2) | `test_history_filter_and_detail` ✅ | |
| EMP-9 | Manager comments and rejection reasons visible (3.2) | `test_rejection_reason_visible_to_employee` ✅ | |
| EMP-10 | Withdraw pending (3.2) | `TestWithdrawCancel::test_withdraw_only_pending_only_owner`, `test_withdraw_and_cancel_via_http` ✅ | |
| EMP-11 | Cancel approved before start, balance restored (3.2) | `test_cancel_before_start_restores_balance`, `test_cannot_cancel_on_start_date`, `test_withdraw_and_cancel_via_http` ✅ | |
| MGR-1 | Pending requests from direct reports (3.3) | `TestManagerPortal::test_queue_review_and_approve` ✅ | ✅ |
| MGR-2 | Balance, dates, duration, reason during review (3.3) | same test (review page) ✅ | ✅ |
| MGR-3 | Approve / reject with comments (3.3) | `test_queue_review_and_approve`, `test_reject_needs_comment`, `TestDecide::*` ✅ | |
| MGR-4 | Team availability across requested dates (3.3) | `test_team_availability_lists_colleague` ✅ | ✅ (date-wise list, weekends/holidays marked) |
| MGR-5 | Team upcoming approved leave (3.3) | `test_upcoming_and_history` ✅ | |
| MGR-6 | Team history and previous decisions (3.3) | `test_upcoming_and_history` (+ action timeline on every request) ✅ | |
| MGR-7 | Personal leave via the employee workflow (3.3) | `test_manager_applies_personal_leave` ✅ | |
| HR-1 | Active employees, on leave today, org pending (3.4) | `TestHRPortal::test_dashboard_kpis` ✅ | ✅ |
| HR-2 | Add and update employees (3.4) | `test_create_employee_auto_allocates`, `test_create_employee_requires_password_and_unique_email`, `test_edit_assigns_manager_and_role` ✅ | |
| HR-3 | Assign department, reporting manager, role (3.4) | `test_edit_assigns_manager_and_role`, `TestEmployees::test_manager_validation` ✅ | |
| HR-4 | Activate / deactivate (3.4) | `test_toggle_active`, last-HR guard `test_last_hr_guard_via_http`, `TestEmployees::test_last_active_hr_*` ✅ | |
| HR-5 | Create / update departments (3.4) | `test_departments_crud` ✅ | |
| HR-6..9 | Leave types: create/configure, entitlement, paid/unpaid, enable/disable (3.4) | `test_leave_type_create_toggle_and_reclassify`, `TestPaidSnapshot::*` ✅ | |
| HR-10 | Allocate initial balances (3.4) | `test_allocate_and_adjust`, `TestBalances::test_allocate_idempotent_with_audit`, auto-allocation on creation `TestEmployees::test_create_auto_allocates_current_year` ✅ | |
| HR-11 | Employee-wise balances (3.4) | `test_hr_can_open_all_hr_pages` (balances page with employee filter) ✅ | |
| HR-12 | Manual adjustment with recorded reason (3.4) | `TestBalances::test_adjust_requires_reason_and_floor`, `test_allocate_and_adjust` ✅ | |
| HR-13 | Holidays add / update / remove (3.4) | `test_holidays_crud` ✅ | |
| HR-14 | Org-wide records filtered by employee, type, status (3.4) | `test_records_filters` ✅ | ✅ (mobile) |
| HR-15 | CSV export (3.4) | `test_csv_export_filtered_and_injection_safe` ✅ | |
| HR-16 | Approvals for employees without an active manager (3.4, 5) | `TestDecide::test_hr_fallback_*`, `TestAuthorization::test_hr_fallback_queue_after_manager_deactivated`; HR direct reports `test_hr_approves_own_direct_report`, `test_hr_approves_direct_report_via_http` ✅ | ✅ (HR fallback badge) |
| AUTO-1 | Duration calculation (4) | see EMP-5 ✅ | |
| AUTO-2 | Balance validation and reservation for pending (4) | `TestApply::test_reserves_paid_balance_and_logs` ✅ | |
| AUTO-3 | Balance updates on approve / reject / withdraw / cancel (4) | `TestDecide`, `TestWithdrawCancel` ✅ | |
| AUTO-4 | No duplicate or overlapping requests (4) | `test_duplicate_and_overlap`; concurrent: `test_parallel_identical_submissions_create_exactly_one`, `test_parallel_overlapping_submissions_create_exactly_one` (PostgreSQL) ✅ | |
| AUTO-5 | No unauthorized approvals or duplicate deductions (4) | `TestDecide::test_unrelated_manager_cannot_decide`, `test_hr_cannot_override_active_manager`, `test_no_self_approval_hr_without_manager`, `test_double_decision_refused_no_double_deduction`; concurrent `test_parallel_approvals_deduct_once`, `test_approve_vs_withdraw_race_single_transition`, `test_mixed_operations_keep_balance_invariant`, `test_parallel_submissions_never_overdraw_balance` (PostgreSQL) ✅ | |
| AUTO-6 | Historical records kept (4) | requests never deleted (FK `PROTECT`); `LeaveAction` timeline; `TestPaidSnapshot::test_historical_rows_unchanged_and_new_requests_use_new_class` ✅ | |
| SCOPE | Single org; single-level + HR fallback; Jan–Dec; full days; Sat/Sun/holidays non-working; HR-managed accounts; date-wise lists (5) | `test_invalid_dates[two leave years]`, `TestWorkingDays`, HR fallback tests ✅ | |
| WF | Unpaid leave: same approval flow, no reservation (7) | `test_unpaid_needs_no_balance`, `test_unpaid_flows_do_not_touch_balances` ✅ | |

## Deliverables (report §6)
| # | Deliverable | Status |
|---|---|---|
| DEL-1 | Functional, responsive web app at a public URL | Responsive layout checked at 375px and desktop ✅ · Public URL: pending Render Blueprint (see PLAN.md §14) |
| DEL-2 | Employee, Manager and HR portals | ✅ |
| DEL-3 | Complete application, approval and cancellation workflows | ✅ |
| DEL-4 | Automated balance tracking and validation | ✅ |
| DEL-5 | Employee, department, leave policy and holiday management | ✅ |
| DEL-6 | Team availability overview and CSV reporting | ✅ |
| DEL-7 | Persistent storage with sample organizational records | PostgreSQL on Render + `seed_demo` ✅ (live check pending) |
| DEL-8 | Demo credentials for all three roles | README §1 (password shared privately) ✅ |
| DEL-9 | Tested core workflows | 100 tests: 93 on SQLite + 7 PostgreSQL concurrency tests; full suite 100/100 on PostgreSQL ✅ |
| DEL-10 | Source code repository | Private GitHub repo `prachichatur04/hrms-leave` ✅ |
| DEL-11 | Setup and usage guide | `README.md` ✅ |

## Live smoke test (public URL)
To be completed after deployment. Steps: `/healthz` → sign in as each role → employee applies → manager sees availability and rejects with a reason → employee sees the reason and re-applies → manager approves → balance moves → employee cancels before start → balance restored → HR deactivates `manager2@` and sees that team's pending requests in the fallback queue (then re-activates) → HR adds a holiday and the preview excludes it → HR adjusts a balance with a reason → CSV opens in a spreadsheet → deactivated login refused → phone-width layout.
