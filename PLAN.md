# PLAN.md — HRMS Leave Management System

**Source of truth:** `HRMS_Leave_Management_Report.pdf` ("Feature Scope & Deliverables", 4 pages, 48-hour delivery).
**Legend used throughout:** **[R]** = confirmed requirement from the report (with section ref) · **[A]** = assumption to fill a gap · **[D]** = proposed technical decision · **[Q]** = open item flagged for your review.

**Decisions already confirmed by you (2026-12-03):**
- New dedicated repository (not inside `fde-practice`, which holds an unrelated Supplier Order app).
- Organization timezone: **Asia/Kolkata (IST)**, configurable through an environment variable.
- Hosting: **Render free plan only**. The risks are accepted and documented (§11, §13).
- Leave start date must be **today or later** (no backdated requests). Backdated cases go through HR's manual balance adjustment.

**Plan approved (2026-12-04), with these corrections — now binding:**
- Defaults §1.2 #1–#6 approved as written (#16 = no self-service password change).
- **Login rate limiting** is in scope: `django-axes` (established, DB-backed; no extra infrastructure).
- **Concurrency:** balances stay consistent under concurrent submissions *and* decisions (fixed lock order, §5.7). Postgres concurrency tests run **right after the leave engine (Phase 3)**, not in Phase 7.
- **Paid/unpaid snapshot:** each request stores `is_paid` at submission. Reclassifying a leave type never changes historical or in-flight requests (§4, §5).
- **HR admins approve their own direct reports** as well as fallback approvals (§5.4).
- **Last active HR admin guard:** the last active HR admin can't be deactivated or have their role changed (§5.8).
- **Auto-allocation:** creating an employee automatically allocates the current year's entitlements for all active paid leave types (§5.6).
- Compatibility and free-tier limits **verified** (§2.1). The timeline is re-planned against the original deadline (§13.1).

---

## 1. Requirements Analysis

### 1.1 Committed features (traceability IDs used in tests and the acceptance checklist)

| ID | Requirement [R] | Report § |
|---|---|---|
| AUTH-1 | Secure login and logout | 3.1 |
| AUTH-2 | Separate dashboards for Employee, Manager and HR Admin | 3.1 |
| AUTH-3 | Access to information and functions based on role | 3.1 |
| AUTH-4 | Deactivated accounts are blocked | 3.1 |
| EMP-1 | Dashboard: personal info, department, reporting manager | 3.2 |
| EMP-2 | Dashboard: allocated / approved / pending / available balance per leave type | 3.2 |
| EMP-3 | Dashboard: recent requests + upcoming company holidays | 3.2 |
| EMP-4 | Apply: leave type, dates, reason | 3.2 |
| EMP-5 | Duration calculated automatically, excluding weekends and holidays | 3.2, 4 |
| EMP-6 | Validate balance; block duplicate, overlapping and invalid requests | 3.2, 4 |
| EMP-7 | Statuses: Pending, Approved, Rejected, Withdrawn, Cancelled | 3.2 |
| EMP-8 | History filterable by status | 3.2 |
| EMP-9 | See manager comments and rejection reasons | 3.2 |
| EMP-10 | Withdraw a pending request | 3.2 |
| EMP-11 | Cancel approved leave before its start date; balance restored automatically | 3.2, 7 |
| MGR-1 | See pending requests from direct reports | 3.3 |
| MGR-2 | See the employee's balance, dates, duration and reason while reviewing | 3.3 |
| MGR-3 | Approve, or reject with comments | 3.3 |
| MGR-4 | See team availability across the requested dates | 3.3 |
| MGR-5 | See the team's upcoming approved leave | 3.3 |
| MGR-6 | See team leave history and past approval decisions | 3.3 |
| MGR-7 | Apply for personal leave using the employee workflow | 3.3 |
| HR-1 | Dashboard: total active employees, employees on leave today, pending requests across the org | 3.4 |
| HR-2 | Add and update employees | 3.4 |
| HR-3 | Assign department, reporting manager and role | 3.4 |
| HR-4 | Activate and deactivate accounts | 3.4 |
| HR-5 | Create and update departments | 3.4 |
| HR-6 | Create and configure leave types (e.g. Casual, Sick, Annual, Unpaid) | 3.4 |
| HR-7 | Set annual entitlement per leave type | 3.4 |
| HR-8 | Mark a leave type paid or unpaid | 3.4 |
| HR-9 | Enable or disable a leave type | 3.4 |
| HR-10 | Allocate initial balances to employees | 3.4 |
| HR-11 | View balances per employee | 3.4 |
| HR-12 | Adjust allocations manually, with a recorded reason | 3.4 |
| HR-13 | Add, update and remove holidays; one central holiday list | 3.4 |
| HR-14 | View leave requests across the org; filter by employee, leave type and status | 3.4 |
| HR-15 | Export leave records as CSV | 3.4 |
| HR-16 | Handle approvals for employees with no active reporting manager | 3.4, 5 |
| AUTO-1..6 | Duration calculation; balance validation and reservation for pending requests; balance updates on approve, reject, withdraw and cancel; block duplicates and overlaps; block unauthorized approvals and double deductions; keep historical records | 4 |
| SCOPE | One organization; one approval level with HR fallback; Jan–Dec leave year; full days only; Sat, Sun and holidays are non-working; HR manages accounts and entitlements; date-wise lists (no calendar widget) | 5 |
| WF | Unpaid leave goes through the same approval flow but reserves no balance | 7 |
| DEL-1..11 | Public URL, responsive; 3 portals; full workflows; balance tracking; management screens; team availability + CSV; persistent storage + sample data; demo logins for 3 roles; tested core workflows; source repo; setup and usage guide | 6 |

### 1.2 Ambiguities and decisions (each one is flagged; defaults are the simplest reading of the report)

| # | Ambiguity | Proposed default | Tag |
|---|---|---|---|
| 1 | Leave spanning two leave years (e.g. 29 Dec–2 Jan) | **Reject**: "Leave cannot span two leave years; submit two requests." Balances are per year (§5). | [A][Q] |
| 2 | HR adds or removes a holiday after a request was made | Store the duration at submission and **never recalculate** it. HR fixes edge cases with a manual adjustment. | [A][Q] |
| 3 | Changing a leave type's entitlement | Applies only to **future** allocations. Existing balances change only through an explicit adjustment. | [A] |
| 4 | New employee's balance | **Allocated automatically on creation** for the current year: full entitlement of every active paid type, **no pro-rating**. HR adjusts if needed. "Allocate year" (bulk, idempotent) covers new years and newly created types. | [A] approved + correction |
| 5 | Carry-forward / year-end rollover | **Out of scope** (not in the report). HR runs "Allocate for year YYYY" for the new year. | [A] |
| 6 | Does HR Admin apply for personal leave? | Yes, using the same workflow (HR staff are employees too; costs no new screens). A request is never approved by the person who made it. | [A][Q] |
| 7 | Who can be a reporting manager | An **active** user with role Manager or HR Admin. No self-reference, no reporting cycles. | [D] |
| 8 | Meaning of "no active reporting manager" (HR-16) | The employee's manager is empty **or** deactivated. Checked at decision time. Then any HR Admin except the requester may decide. HR does **not** override active managers. An HR Admin who **is** the active reporting manager decides as that manager (direct reports). | [R]+[A] + correction |
| 9 | Deactivated employee with pending or approved requests | Requests are kept unchanged. Login is blocked. HR can still view them, and decide them under the fallback rule if needed. No automatic withdrawal. | [A][Q] |
| 10 | Unpaid leave limits | No balance and no cap. Still subject to the overlap, duplicate and working-day checks. Shown as "taken days" only. | [A] |
| 11 | "Duplicate" vs "overlapping" | Duplicate = same dates and type while Pending/Approved. Overlap = any date intersection with the employee's own Pending/Approved requests, any type. Both are rejected with distinct messages. | [D] |
| 12 | Invalid requests | End before start; zero working days in the range; start in the past (IST); disabled leave type; empty reason; longer than 1 year; range over 2 years. | [D] |
| 13 | "Cancel before its start date" | Allowed only while `today (IST) < start_date`. Leave starting today cannot be cancelled. | [R]+[D] |
| 14 | Who can withdraw or cancel | Only the requesting employee. | [A] |
| 15 | Rejection comment | **Required**. Approval comment is optional. | [R] "record reason" |
| 16 | Initial passwords and password changes | HR sets the initial password when creating an employee and can reset it on edit. No email delivery. **Self-service "change my password" is not in the report**, so it is not planned unless you approve it. | [Q] |
| 17 | Team availability scope | The manager's direct reports, shown date by date across the requested range, listing who has Approved (and, labelled, Pending) leave each day. | [R]+[D] |
| 18 | "Employees on leave today" | Approved requests where start ≤ today ≤ end, and today is a working day. | [D] |
| 19 | CSV columns | Employee code, name, department, leave type, paid/unpaid, start, end, working days, status, applied at, decided by, decided at, comment. Uses the current filters. | [D] |
| 20 | Removing a holiday | Hard delete is allowed. Past requests keep their stored duration (see #2). | [D] |
| 21 | Removing employees, departments or leave types | No hard delete (keeps history). Deactivate or disable instead. Departments: rename and an active flag. | [D] |
| 22 | Changing a leave type paid ↔ unpaid | Affects **new** requests only. Existing requests keep their `is_paid` snapshot, so their balance effects (release/convert/restore) are unchanged. Turning a type paid requires HR to allocate balances (Allocate year). | correction |
| 23 | Last active HR admin | Deactivating them, or changing their role away from HR, is refused with a clear message. | correction |
| 24 | Login rate limiting | `django-axes`: lock out after 5 failed attempts per (username + IP) for 15 minutes. Stored in the database. Lockout page shows a friendly message. | correction |

### 1.3 Edge cases to cover (tests in §10)
Weekend-only or holiday-only range → 0 days, rejected · request covers a holiday → day excluded · two concurrent submissions with overlapping dates · two concurrent approvals of the same request · approve after the employee withdrew · cancel on the start date → rejected · balance exactly equal to the request → allowed · one day over → rejected · paid balance with pending reservations already counted · unpaid type with zero allocation → allowed · manager deactivated while a request is pending → moves to the HR queue · HR requests own leave and has no manager → another HR must approve · employee deactivated mid-session → next request logged out · leave type disabled while a request is pending → request can still be decided · adjustment that would push allocation below used + reserved → rejected · reporting cycle A→B→A → rejected · year boundary request → rejected · ID tampering on any URL → 404/403.

### 1.4 Dependencies
Business logic (§5) depends on the data model (§4). Every portal depends on auth and the scoping helpers. The manager and HR portals depend on the leave engine. CSV export depends on the HR record filters. Deployment depends on the Postgres config being in place from Phase 1.

---

## 2. Technology Stack [D]

| Layer | Choice | Why |
|---|---|---|
| Language | **Python** (already installed) | Your existing environment. One language for everything. |
| Framework | **Django 5.2 LTS** (server-rendered) | Ships with auth, sessions, password hashing, CSRF, forms validation, ORM, migrations, `transaction.atomic` / `select_for_update`, and a test client. These are exactly the hard parts of this app, already built and battle-tested. Fastest secure route to a CRUD + workflow app in 48h. |
| UI | Django templates + **Bootstrap 5** (vendored, served by WhiteNoise) + a little vanilla JS | Professional, responsive look with no SPA build chain and no separate API surface to secure. |
| Database | **PostgreSQL** on Render (prod); SQLite for fast local dev and tests | Render's free web-service disk is ephemeral, so persistent data must live in Postgres. Row locks (`SELECT … FOR UPDATE`) are real on Postgres. A concurrency test runs against Postgres before release (§10). |
| DB driver/config | `psycopg[binary]` 3, `dj-database-url` | Standard. Reads `DATABASE_URL`. |
| App server / static | `gunicorn`, `whitenoise` | Standard Django-on-Render setup. No CDN or extra service. |
| Testing | `pytest`, `pytest-django`, `factory_boy` (optional; plain helpers are fine) | Fast, readable tests. |
| Hosting | **Render** free web service + Render free Postgres, defined in `render.yaml` | Your existing account. Infrastructure as code. |

**Rejected:** FastAPI + React (two codebases, hand-built auth, CSRF and admin forms; slower and riskier in 48h). Flask (would mean assembling auth, forms and migrations by hand). The Django admin as the HR portal (the report requires a dedicated, role-specific HR portal; the admin stays disabled in prod, or limited to a superuser for emergencies).

### 2.1 Verified compatibility and hosting limits (checked 2026-12-04)
**Packages (PyPI metadata):**

| Package | Version | Python 3.13 | Python 3.14 |
|---|---|---|---|
| Django | 5.2.20 (LTS) | ✅ | ✅ |
| psycopg | 3.3.9 | ✅ | ✅ |
| django-axes | 9.1.0 (Django 5.2 ✅) | ✅ | ✅ |
| whitenoise | 6.12.0 (Django 5.2 ✅) | ✅ | ✅ |
| dj-database-url | 3.1.2 | ✅ | ✅ |
| gunicorn | 27.0.1 | ✅ | not listed in classifiers |

→ **Decision: pin Python 3.13** locally (`/opt/homebrew/bin/python3.13` is installed) and on Render (`.python-version` = `3.13`). Every dependency lists 3.13 explicitly.

**Render** ([Setting your Python version](https://render.com/docs/python-version)): Render honours a `.python-version` file in the repo root (major.minor is enough) or the `PYTHON_VERSION` env var. The default for new services is 3.14.x, so pinning is required.

**Render free tier** ([Deploy for Free](https://render.com/docs/free)):
- Free web services spin down after **15 minutes** idle; waking takes **about 1 minute**. 750 free instance-hours per workspace per month. No persistent disk; Render may restart them at any time; single instance.
- Free Postgres **expires 30 days after creation**, with a **14-day grace period** to upgrade before Render deletes it. **1 GB** storage. **No backups.** Only **one** free Postgres per workspace.
- Implications: all data lives in Postgres. Migrations and seeding run in the build command (it doesn't depend on Shell or pre-deploy access). The handover records the DB expiry date and the recovery steps. A second, throwaway Render Postgres for testing isn't possible on free, so **concurrency tests run on a local Postgres 16** (Homebrew `postgresql@16` is already installed — nothing new to install).

---

## 3. Architecture

### 3.1 Shape
A single Django monolith with server-rendered pages. Browser → Render (HTTPS) → gunicorn → Django → Postgres. No background workers, no cache, no external services.

### 3.2 Project structure
```
hrms-leave/
├── PLAN.md  README.md  render.yaml  requirements.txt  .env.example  .gitignore  .python-version
├── manage.py
├── config/                 # settings.py (env-driven), urls.py, wsgi.py
├── accounts/               # custom User (email login, role, dept, manager), Department; login/logout; role mixins; HR employee & dept views
├── leave/
│   ├── models.py           # LeaveType, LeaveBalance, BalanceAdjustment, Holiday, LeaveRequest, LeaveAction
│   ├── services.py         # THE leave engine: apply / withdraw / approve / reject / cancel / allocate / adjust  (only place that mutates balances)
│   ├── calendar.py         # working-day calculation (pure functions)
│   ├── selectors.py        # role-scoped querysets: visible_requests(user), approvable_requests(user), team_availability(...)
│   ├── forms.py  views/ (employee.py, manager.py, hr.py)  urls.py
│   └── management/commands/seed_demo.py
├── templates/              # base.html (role-aware nav), per-portal templates, partials
├── static/                 # vendored bootstrap, app.css, app.js
└── tests/                  # unit (calendar, services), integration (views), authz matrix, concurrency
```

### 3.3 Responsibilities and data flow
- **Views** are thin: authenticate → check role → parse the form → call a service → redirect with a flash message (POST-Redirect-GET).
- **Services** run every state change inside one `transaction.atomic()` block with row locks, and write a `LeaveAction` audit row.
- **Selectors** are the only way views load records. They always filter by what the current user may see, so object-level access is enforced in one place.
- **Calendar** is pure (dates + holiday set → working days), so it is easy to unit-test.

---

## 4. Database Design

| Model | Key fields | Constraints / notes |
|---|---|---|
| **Department** | name, is_active | `name` unique (case-insensitive) |
| **User** (custom `AbstractUser`, email login) | email, first/last name, employee_code, role ∈ {EMPLOYEE, MANAGER, HR}, department FK, manager FK→User (nullable), designation, date_joined, is_active | email and employee_code unique. Manager ≠ self. Manager must be active MANAGER/HR and must not create a cycle (validated in the form/service). Custom user model is set up **before the first migration** (Django requirement). |
| **LeaveType** | name, code, annual_entitlement (int ≥ 0), is_paid, is_active | name and code unique. Unpaid types ignore entitlement. |
| **LeaveBalance** | user, leave_type, year, allocated, used, reserved (all int ≥ 0) | **unique(user, leave_type, year)**. CHECK `used + reserved <= allocated`, CHECK all ≥ 0. Available = allocated − used − reserved (computed, never stored). Paid types only. |
| **BalanceAdjustment** | balance FK, delta (int ≠ 0), reason (required), kind ∈ {INITIAL, MANUAL}, created_by, created_at | Append-only audit trail (HR-12). |
| **Holiday** | date, name | `date` unique |
| **LeaveRequest** | employee, leave_type, **is_paid (snapshot at submission)**, start_date, end_date, working_days, year, reason, status ∈ {PENDING, APPROVED, REJECTED, WITHDRAWN, CANCELLED}, decided_by, decided_at, decision_comment, created_at, updated_at | CHECK `end_date >= start_date`, CHECK `working_days > 0`. Index on (employee, status, start_date, end_date). Never hard-deleted (AUTO-6). |
| **LeaveAction** | request FK, action, from_status, to_status, actor, comment, created_at | Append-only history of every transition (MGR-6 "previous approval decisions", AUTO-6). |

**Integrity approach:** constraints in the database (unique, check, FK `PROTECT` for history-bearing rows) + validation in services + row locks inside transactions. Balances change **only** in `services.py`.

---

## 5. Business Logic

### 5.1 Working-day calculation (EMP-5)
`working_days(start, end) = count(d in [start..end] where d.weekday() < 5 and d not in holidays)`. One query loads the holidays in the range. Leave is in full days only [R §5].

### 5.2 State machine
```
              withdraw (employee)             
  PENDING ───────────────────────────► WITHDRAWN   reserved −= days (paid)
     │ approve (authorized approver)
     ├──────────────────────────────► APPROVED    reserved −= days; used += days (paid)
     │ reject + reason                   │ cancel (employee, today < start)
     └──────────────────────────────► REJECTED   └──────► CANCELLED   used −= days (paid)
                                     reserved −= days
```
Every other transition is refused with a clear error. Unpaid types follow the same transitions without touching balances [R §7].

### 5.3 Apply (EMP-4/5/6, AUTO-1/2/4)
In one transaction:
1. **Lock the employee's User row** (`select_for_update`). This serializes that employee's submissions, so double-clicks and parallel tabs can't create overlapping requests.
2. Validate: type active; start ≥ today (IST); end ≥ start; same leave year; working_days > 0; no duplicate or overlapping Pending/Approved request.
3. Paid types: lock the `LeaveBalance` row and require `available ≥ working_days` (and that a balance exists for the year: "No allocation for this leave type in YYYY — contact HR").
4. Create the request as PENDING; `reserved += days`; write `LeaveAction(SUBMITTED)`.

### 5.4 Decide: approve / reject (MGR-3, HR-16, AUTO-5)
1. Lock the LeaveRequest row and require `status == PENDING` (a second click or a parallel approver gets "This request was already decided").
2. **Authorization** (`can_decide(actor, request)`): actor is active, actor ≠ requester, AND (actor is the requester's reporting manager — this includes **HR Admins deciding for their own direct reports** — OR (actor is an HR Admin AND the requester has no active manager)). The HR approvals queue lists both groups.
3. Lock the balance and apply the delta (§5.2). The CHECK constraint is the last line of defence against double deductions.
4. Record the decision fields and the `LeaveAction`.

### 5.5 Withdraw / cancel (EMP-10/11)
Same pattern: lock, check status, owner and date rule, move the balance, log the action.

### 5.6 Allocation and adjustment (HR-10/12)
- **On employee creation (automatic):** in the same transaction that creates the user, allocate the current leave year's (IST) entitlement for every active paid type, each with an INITIAL adjustment.
- **Allocate year:** for chosen employees (or all active ones) × active paid types, create a missing `LeaveBalance` with `allocated = entitlement` plus an INITIAL adjustment. Idempotent: existing balances are skipped and reported.
- **Adjust:** lock the balance; the new `allocated` must stay ≥ used + reserved; a reason is required; write a MANUAL adjustment.

### 5.7 Concurrency (balances stay consistent under parallel submissions and decisions)
- **Fixed lock order** in every service: (employee row **or** request row) → **balance row last**. No operation waits on another lock while holding a balance lock, so lock cycles (deadlocks) can't form.
  - apply: `User(employee)` → `LeaveBalance`
  - approve / reject / withdraw / cancel: `LeaveRequest` → `LeaveBalance`
  - adjust / allocate: `LeaveBalance` only
- After acquiring locks, the service **re-reads** status and balance and re-validates; nothing is trusted from before the lock.
- Balance arithmetic happens on the locked row. The DB CHECK (`used + reserved ≤ allocated`, all ≥ 0) and UNIQUE constraints are the backstop against any missed path.
- Read-committed isolation (the Postgres default) is enough with these locks. UI adds the PRG pattern and disable-on-submit buttons.
- **Proven by tests on real Postgres in Phase 3:** parallel overlapping submissions → exactly one created. Parallel submissions that together exceed the balance → only the ones that fit succeed. Parallel approve + approve, and approve + withdraw on the same request → exactly one transition. In every case the final balance equals the sum of surviving requests.

### 5.8 Last active HR admin guard
Deactivating an HR admin or changing their role away from HR locks all active HR rows (`select_for_update`), counts them, and refuses if the change would leave zero. Enforced in the service layer (used by the HR forms) and covered by tests.

---

## 6. Routes / Contracts
Server-rendered HTML routes. Every POST requires CSRF and login. A role failure returns 403; a record outside the user's scope returns **404** (so record existence doesn't leak). Validation errors re-render the form with field messages (HTTP 200); service errors appear as flash messages.

| Route | Methods | Roles | Input → Output |
|---|---|---|---|
| `/login`, `/logout` | GET/POST, POST | public / any | email+password → role dashboard redirect |
| `/` | GET | any | redirects to the dashboard for the user's role |
| `/me/dashboard` | GET | all | EMP-1/2/3 |
| `/me/leave/new` | GET/POST | all | type, start, end, reason → request detail or errors |
| `/me/leave/preview` | GET (JSON) | all | start, end → `{working_days, holidays_in_range}` (live preview) |
| `/me/leave` | GET | all | own history, `?status=` filter |
| `/me/leave/<id>` | GET | owner (+ approver, HR) | detail + action timeline |
| `/me/leave/<id>/withdraw`, `/cancel` | POST | owner | state change |
| `/team/approvals` | GET | Manager; HR (fallback queue) | pending requests the user may decide |
| `/team/approvals/<id>` | GET/POST | authorized approver | balance, dates, duration, reason, **team availability**; approve/reject + comment |
| `/team/upcoming`, `/team/history` | GET | Manager | MGR-5, MGR-6 |
| `/hr/dashboard` | GET | HR | HR-1 |
| `/hr/employees` (+`/new`, `/<id>/edit`, `/<id>/toggle-active`) | GET/POST | HR | HR-2/3/4 |
| `/hr/departments` (+new/edit) | GET/POST | HR | HR-5 |
| `/hr/leave-types` (+new/edit/toggle) | GET/POST | HR | HR-6..9 |
| `/hr/balances` (+`/allocate`, `/<id>/adjust`) | GET/POST | HR | HR-10..12 |
| `/hr/holidays` (+new/edit/delete) | GET/POST | HR | HR-13 |
| `/hr/requests` (+`/export.csv`) | GET | HR | HR-14/15, filters: employee, type, status |
| `/healthz` | GET | public | `ok` + DB ping (Render health check) |

---

## 7. UI/UX
- **Layout:** Bootstrap 5. Top bar (app name, user, role badge, logout) and a role-aware sidebar that collapses to a hamburger menu on mobile. Tables become stacked cards on small screens. Statuses use consistent coloured badges (Pending amber, Approved green, Rejected red, Withdrawn/Cancelled grey).
- **Employee:** Dashboard (profile card, one balance card per type showing Allocated / Approved / Pending / Available, recent requests, upcoming holidays) · Apply form (date pickers, live "N working days, excludes: …" preview, available balance shown for the selected type) · My Leave (status filter tabs, Withdraw/Cancel buttons only where allowed, with a confirm dialog) · Request detail (timeline of actions and comments).
- **Manager:** everything above, plus Approvals (count badge in the nav) → Review page (request facts, employee balance, a date-wise availability list of team members off each day, Approve / Reject with comment, rejection reason required) · Team Upcoming · Team History.
- **HR:** Dashboard (3 KPI cards + links) · Employees (search, active filter, add/edit form, activate/deactivate) · Departments · Leave Types · Balances (filter by employee and year, Allocate Year wizard, Adjust modal with reason) · Holidays (by year) · Leave Records (filters + Export CSV) · Approvals (fallback queue).
- **Feedback:** flash messages for every action, inline field errors, empty states, disable-on-submit buttons. Accessible labels and keyboard-friendly forms.

---

## 8. Security
- **Authentication:** Django sessions; email + password; PBKDF2 hashing; Django password validators; session expires on browser close plus an idle timeout (e.g. 8h); `login_required` by default (middleware or mixins).
- **Deactivation (AUTH-4):** `is_active=False`. Django's `ModelBackend` rejects inactive users at login **and** when the session is reloaded, so open sessions end on the next request. Covered by a test.
- **Authorization:** role mixins (`EmployeeArea`, `ManagerArea`, `HRArea`) on every view. **Record-level checks** through `selectors.py` (scoped querysets) and `can_decide` / `can_withdraw` / `can_cancel` in services. Services re-check permissions, not only views. An **authorization matrix test** hits every route as every role.
- **Input validation:** Django forms with server-side validation (client-side is cosmetic only). ORM only, no raw SQL. Auto-escaping templates. **CSV formula-injection** guard (prefix cells starting with `= + - @` with `'`).
- **Transport/headers (prod):** `DEBUG=False`, `SECURE_SSL_REDIRECT`, `SECURE_PROXY_SSL_HEADER`, secure + HttpOnly cookies, `CSRF_TRUSTED_ORIGINS`, HSTS, `X_FRAME_OPTIONS=DENY`, strict `ALLOWED_HOSTS`.
- **Secrets:** `SECRET_KEY`, `DATABASE_URL`, `DEMO_PASSWORD` only in Render env vars (`generateValue` for SECRET_KEY in `render.yaml`) and a local `.env` that is git-ignored. Commit only `.env.example`.
- **Login rate limiting:** `django-axes` (DB-backed, no cache or extra services). 5 failed attempts per username + IP → 15-minute lockout; a successful login resets the counter. Behind Render's proxy, the client IP comes from `X-Forwarded-For` (configured through axes' IP settings). Tested in Phase 4.
- Django admin is not exposed in prod (or limited to superusers on a non-obvious path).

---

## 9. Implementation Plan (incremental, each phase independently testable)

| Phase | Scope | Depends on | Est. | Done when |
|---|---|---|---|---|
| **0. Bootstrap** | New repo, venv, Django project, settings from env, custom User, Postgres config, `/healthz`, `render.yaml`, README skeleton; compatibility checks (§2) | — | 1.5h | `manage.py check` passes; tests run; pushed to GitHub |
| **1. Early deploy** | Create the Render Postgres + web service from `render.yaml`; build runs migrate + collectstatic | 0 | 1h | Public URL serves `/healthz` = ok against Render Postgres |
| **2. Data model + seed** | All models, constraints, migrations; `seed_demo` (idempotent) | 0 | 3h | Migrations apply on SQLite and Postgres; seed creates the demo org; constraint tests pass |
| **3. Leave engine + Postgres concurrency** | `calendar.py`, `services.py`, `selectors.py`, full unit tests; **concurrency tests on local Postgres 16 immediately after** | 2 | 5h | All state transitions, validations, balance maths, authz rules, HR-guard and auto-allocation covered; **concurrency suite green on Postgres** |
| **4. Auth + Employee portal** | Login/logout, **django-axes rate limiting**, role routing, base layout, employee dashboard, apply (with preview), history, detail, withdraw, cancel | 3 | 4.5h | EMP-1..11 work in the browser; lockout tested; view tests green; **deploy #2** |
| **5. Manager portal** | Approvals queue, review with team availability, decide, upcoming, history | 4 | 3.5h | MGR-1..7 work; HR fallback queue works; **deploy #3** |
| **6. HR portal** | Dashboard, employees, departments, leave types, balances (allocate/adjust), holidays, records + CSV | 3,4 | 6h | HR-1..16 work; **deploy #4** |
| **7. Hardening** | Authz matrix test, re-run concurrency suite on Postgres, edge-case sweep, responsive pass (mobile/tablet), security settings check, error pages | 4–6 | 3h | All tests green; `check --deploy` clean; mobile layout verified |
| **8. Release + handover** | Final deploy, seed prod, smoke test on the public URL, README / setup + usage guide, acceptance checklist | 7 | 2.5h | §12 checklist fully ticked against the live URL |

Total build estimate ≈ **30h of focused work**. The rest of the 48h is rest and contingency (§13).

---

## 10. Testing Strategy
- **Unit (fast, SQLite):** working-day calculation (weekends, holidays, single day, all non-working, ranges spanning months); every service transition and refusal; balance arithmetic; overlap and duplicate detection; year-boundary rule; adjustment floor; manager-cycle validation; CSV escaping.
- **Integration (Django test client):** each portal flow end to end through HTTP. Form errors render. Flash messages appear. CSV content and headers are correct.
- **Authorization matrix:** a parametrised test over (route × role × ownership) asserting 200/302/403/404. Includes ID tampering (employee B's request id while logged in as employee A), manager of team X deciding team Y, HR deciding while an active manager exists, self-approval, deactivated user's session.
- **Concurrency (Postgres, run in Phase 3 right after the engine, re-run in Phase 7):** real threads, each with its own DB connection, against a **local Postgres 16** (Homebrew `postgresql@16`, already installed; a throwaway data directory, started and stopped by a helper script). Scenarios are listed in §5.7. Marked `@pytest.mark.postgres` and skipped automatically when `TEST_DATABASE_URL` isn't set. **Never run against the production demo DB.**
- **Regression:** the full suite runs before every deploy (`pytest` must be green; a git pre-push habit, no CI service needed). Every fixed bug gets a test.
- **Manual end-to-end script (on the live URL):** the employee applies → the manager sees the request with availability → rejects with reason → the employee sees the reason → reapplies → approved → the balance moves → the employee cancels before start → the balance is restored. Plus: withdraw; HR fallback after deactivating a manager; HR adds a holiday, then the preview excludes it; HR adjusts a balance with a reason; CSV export opens in a spreadsheet; deactivated login is refused; the layout checked on a phone-width viewport.

---

## 11. Deployment (Render, free plan — confirmed)
- **`render.yaml` blueprint:** one Postgres database (free) + one Python web service (free). `DATABASE_URL` comes from the database. `SECRET_KEY` uses `generateValue`. `DEBUG=false`, `APP_TIMEZONE=Asia/Kolkata`, `PYTHON_VERSION` pinned, `ALLOWED_HOSTS` / `CSRF_TRUSTED_ORIGINS` set to the Render hostname.
- **Build command:** `pip install -r requirements.txt && python manage.py collectstatic --noinput && python manage.py migrate --noinput && python manage.py seed_demo --if-empty`. Running these in the build is the fallback because the plan assumes the free plan has no Shell or pre-deploy step (verified in Phase 0). **Start:** `gunicorn config.wsgi`. Health check path `/healthz`.
- **Persistence:** all data lives in Render Postgres; nothing is written to the web-service disk.
- **Early verification:** Phase 1 deploys a skeleton against the real Postgres within the first ~3 hours. Each later phase redeploys.
- **Free-plan realities (verified §2.1, documented for the client):** (a) the service sleeps after 15 min idle and takes ~1 min to wake. Open the URL a minute before any demo. (b) Free Postgres expires **30 days after creation** (+14-day grace, then deleted). The handover records the exact expiry date and the recovery steps: upgrade the DB in the dashboard, **or** create a new free DB, update `DATABASE_URL`, and redeploy (which re-runs migrations + `seed_demo`). (c) No backups on free. (d) 1 GB storage is far more than this app needs. Accepted risks.
- **Final smoke test:** `/healthz`, login as each demo role, run the manual E2E script (§10) on the live URL, CSV download, mobile viewport.

---

## 12. Handover
- **Demo data (`seed_demo`):** 1 organization; ~4 departments (Engineering, Sales, Operations, Human Resources); ~12 employees including 2–3 managers and 2 HR admins (so HR requests have an approver); leave types Casual (paid), Sick (paid), Annual (paid), Unpaid (unpaid) with sample entitlements **[A — illustrative values, not client policy; HR can change them]**; current-year balances allocated; a handful of Indian national holidays for the current year as **sample** entries **[A]**; requests in every status, including one for an employee whose manager is deactivated (shows the HR fallback).
- **Demo accounts:** `employee@demo…`, `manager@demo…`, `hr@demo…` (+ others). The password comes from the `DEMO_PASSWORD` env var and is shared with you privately, **not committed to the repo**.
- **Documentation (README):** overview, role guide (what each portal does), local setup, running tests, deployment steps, environment variables, free-plan caveats and DB recovery, assumptions list (§1.2).
- **Final acceptance checklist:** a table of every ID from §1.1 (AUTH, EMP, MGR, HR, AUTO, SCOPE, WF, DEL), each with how it was verified (test name and/or manual step) and a ✅ against the live URL.

---

## 13. Timeline and Risks

### 13.1 Schedule — re-planned against the original deadline
**Clock [A]:** the 48 hours run from when the brief and report were received, **Thu 3 Dec 2026 ~22:30 IST** (the report file's download time). **Deadline: Sat 5 Dec 2026 ~22:30 IST.** Implementation began Fri 4 Dec ~14:45 IST, leaving **≈ 31.5 hours**. If the client's clock started at another time, shift the table to match.

| Window (IST) | Work |
|---|---|
| Fri 14:45–16:15 | PLAN corrections, Phase 0, Phase 1 prep (repo pushed; Render blueprint ready) |
| Fri 16:15–18:15 | Phase 2 (models, constraints, seed). Render first deploy once the dashboard step is done |
| Fri 18:15–22:00 | Phase 3 engine + **Postgres concurrency tests** |
| Fri 22:00–22:45 | Break |
| Fri 22:45–Sat 02:00 | Phase 4 (auth, axes, employee portal) + deploy |
| Sat 02:00–09:00 | **Rest (7h)** |
| Sat 09:00–11:30 | Phase 5 (manager) + deploy |
| Sat 11:30–15:00 | Phase 6 (HR + CSV) + deploy |
| Sat 15:00–15:30 | Break |
| Sat 15:30–17:30 | Phase 7 (hardening) |
| Sat 17:30–19:00 | Phase 8 (release, smoke test, docs, checklist) |
| Sat 19:00–22:30 | **Contingency (3.5h)** |

The buffer is smaller than the original plan (3.5h vs 7.5h) because ~16h had already elapsed. The time-boxes above are firm: if a phase overruns by more than 1h, the §13.1 cut list applies.

If the schedule slips, **this is cut first** (polish only, never committed scope): the live duration preview, styling refinements, and the date-wise availability layout simplified to a plain table. Committed features are never dropped without telling you.

### 13.2 Risks
| Risk | Impact | Mitigation |
|---|---|---|
| Python 3.14 / library or Render incompatibility | Blocks start or deploy | Checked in Phase 0; fall back to Python 3.13 |
| Free Postgres expires after handover | Demo dies | Expiry date and one-step recovery in the README; idempotent seed; client informed (accepted) |
| Cold start on free web service | Bad first impression in demo | Warm-up instruction; health check |
| No Shell on free plan | Can't run commands in prod | Migrate and seed in the build command; seeding can also run locally against the external DB URL |
| Concurrency bugs only visible on Postgres | Double deduction | Row locks + CHECK constraints + a dedicated Postgres concurrency test |
| Scope creep (calendar UI, emails, rollover, pro-rating) | Late delivery | Explicitly out of scope (§1.2); log as change requests |
| Open questions (§1.2 [Q]) answered differently later | Rework | Defaults chosen to be the simplest to change (isolated in services) |
| Single developer fatigue | Bugs late in window | Scheduled rest; early deploy; contingency buffer; tests before every deploy |

### 13.3 Out of scope (not in report; will not be built unless you approve a change)
Email/notifications, half-day leave, calendar views, multi-level approval, carry-forward/rollover, pro-rated entitlements, self-service password reset, multi-organization, mobile app, attendance/payroll.

### 13.4 Review items — resolved
All §1.2 defaults #1–#6 and #16 were approved; rate limiting was added (django-axes). No open review items.

---

## 14. Progress log (verified only — updated after each phase)
| Phase | Status | Evidence |
|---|---|---|
| Plan + corrections | ✅ 2026-12-04 | This document |
| 0–2 Bootstrap, data model, seed | ✅ 2026-12-04 | `manage.py check` clean; migrations apply on SQLite + Postgres 16; `seed_demo` creates 12 users, every status, idempotent with `--if-empty`. Pushed to private GitHub repo `hrms-leave` |
| 3 Leave engine | ✅ 2026-12-04 | 48 unit tests (calendar, apply, decide, withdraw, cancel, snapshot, balances, HR guard, auto-allocation, manager validation) green on SQLite **and** Postgres |
| 3 Postgres concurrency | ✅ 2026-12-04 | `scripts/pgtest.sh -m postgres`: 7 threaded tests, green on 8 consecutive runs. **Found and fixed 3 real deadlocks**: (1) user rows now locked `FOR NO KEY UPDATE` so FK key-share locks don't conflict; (2) balance/request locks use `of=("self",)` and LeaveBalance no longer has a joined default ordering (FOR UPDATE was locking joined user/type rows); (3) HR guard locks the HR set in pk order before the target row. **Mutation check:** removing the locks makes 6/7 tests fail |
| 4 Auth + rate limiting + Employee portal | ✅ 2026-12-04 | Login/logout (POST-only logout), role redirect, deactivated session ends on next request, django-axes lockout after 5 failures (HTTP 429) + reset on success; dashboard, apply with live working-day preview, history filter, detail timeline, withdraw/cancel. HTTP tests green; checked in browser (desktop + 375px mobile) |
| 5 Manager portal | ✅ 2026-12-04 | Approvals queue with nav badge, review with balances + date-wise team availability, approve/reject (reason required), upcoming, history; HR fallback queue and HR direct-report approvals. HTTP tests green; review screen checked in browser |
| 6 HR portal + CSV | ✅ 2026-12-04 | KPIs, employees (create with auto-allocation, edit, activate/deactivate, last-HR guard), departments, leave types (paid snapshot preserved), balances (allocate/adjust with reason + history), holidays, records filters, CSV export (filtered, BOM, formula-injection safe). HTTP tests green; dashboard + records checked on mobile |
| 7 Hardening | ✅ 2026-12-04 | Fixed a **deploy blocker** (vendored Bootstrap source-map refs broke `collectstatic` with manifest storage); fixed open redirect on HR toggle `next`; CSRF enforcement test; `check --deploy` clean (HSTS subdomain/preload silenced: shared onrender.com domain); local production-mode run (DEBUG=false, gunicorn, WhiteNoise hashed static) returns 200 for login/static |
| 8 Docs + acceptance | ✅ 2026-12-04 | `README.md` (usage, demo accounts, setup, tests, deploy, env vars, free-plan limits + recovery); `docs/ACCEPTANCE.md` maps every report item to tests |
| Test totals | ✅ | **100 tests**: SQLite 93 passed + 7 skipped (PG-only); **PostgreSQL 100/100** |
| 1/8 Render deploy + live smoke test | ⏳ in progress | First Blueprint build failed at `migrate` (`failed to resolve host dpg-…`: database not reachable during build). **Fix:** migrations + seed moved from `build.sh` to `start.sh` (runtime). Simulated build→start→restart locally: healthz/login 200, seed once, idempotent on restart |

---

## Verification of this plan
Once implementation is approved: each phase's "Done when" column is the gate. The final gate is the §12 acceptance checklist ticked against the live Render URL, with `pytest` fully green.
