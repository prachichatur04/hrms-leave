# HRMS – Leave Management System

A web application for applying for, approving and tracking employee leave. It has three portals: **Employee**, **Manager** and **HR Administrator**.
It is built to the *HRMS – Leave Management System: Feature Scope & Deliverables* report. The traceability matrix is in [`docs/ACCEPTANCE.md`](docs/ACCEPTANCE.md), and the design and decisions are in [`PLAN.md`](PLAN.md).

**Stack:** Python 3.13 · Django 5.2 LTS (server-rendered) · PostgreSQL · Bootstrap 5 · WhiteNoise · gunicorn · django-axes · pytest. Hosted on Render.

---

## 1. Using the application

### Demo accounts
All demo accounts share one password: the value of `DEMO_PASSWORD` set in the Render dashboard. It is shared privately and is never stored in the repository.

| Role | Email | What to try |
|---|---|---|
| HR Administrator | `hr@example.com` (Meera Iyer) | HR dashboard, employees, leave types, balances, holidays, records + CSV; approves requests from her direct reports and from employees with no active manager |
| HR Administrator | `hr2@example.com` (Farhan Ali) | Approves Meera's own leave (an HR admin never approves their own) |
| Manager | `manager@example.com` (Rahul Verma, Engineering) | Pending approvals with team availability; team upcoming leave and history; personal leave |
| Manager | `manager2@example.com` (Sneha Kulkarni, Sales) | Second team |
| Employee | `employee@example.com` (Arjun Mehta, Engineering) | Dashboard, apply, withdraw, cancel |
| Employees | `divya@`, `rohan@`, `neha@`, `aman@`, `kiran@`, `pooja@` `example.com` | Sample data in every status. Kiran and Pooja report to a **deactivated** manager (`manager3@`), so their requests go to HR (fallback) |

All names, entitlements and holidays are illustrative sample data, not client policy. HR can change them in the app.

### What each role can do
- **Everyone (personal leave):** see your profile, balances (allocated / approved / pending / available), recent requests and upcoming holidays. Apply for leave: the duration excludes weekends and holidays, and a live preview shows the number of working days. Filter your history by status. Read manager comments and rejection reasons. **Withdraw** a pending request. **Cancel** approved leave before its start date; the balance is restored automatically.
- **Managers:** review pending requests from direct reports. The review screen shows the employee's balances, the dates, the duration, the reason, and a **date-by-date list of colleagues who are off**. Approve, or reject (a reason is required). See upcoming approved team leave and team history.
- **HR Administrators:** a dashboard with active employees, employees on leave today, and pending requests across the organization. Add and edit employees: assign department, reporting manager and role, and set the initial password. **Creating an employee automatically allocates the current year's paid entitlements.** Activate or deactivate accounts (the last active HR admin is protected). Manage departments, leave types (paid/unpaid, entitlement, enable/disable), balances (allocate a year, or adjust with a recorded reason), holidays, and organization-wide records with filters and **CSV export**. Approve requests from direct reports, and from employees with no active reporting manager.

### Business rules (summary)
- The leave year runs January–December. Leave is in full working days. Saturdays, Sundays and company holidays are non-working.
- Leave must start today or later (organization time zone, Asia/Kolkata). A request cannot span two leave years.
- Paid leave is **reserved** when submitted. It is converted to used on approval, and released on rejection or withdrawal. Cancelling approved leave restores it. Unpaid leave follows the same approval flow without using a balance.
- Duplicate and overlapping requests (Pending/Approved) are refused. Approvals are single-level: the reporting manager decides, with HR as fallback. Nobody approves their own request.
- Each request stores its paid/unpaid classification and duration when submitted. Later changes to leave types or holidays don't rewrite history.
- After 5 failed sign-ins from the same email and IP address, sign-in is locked for 15 minutes.

---

## 2. Local development

```bash
git clone https://github.com/prachichatur04/hrms-leave.git && cd hrms-leave
python3.13 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
cp .env.example .env          # then edit SECRET_KEY and DEMO_PASSWORD
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_demo      # demo organization (password = DEMO_PASSWORD)
.venv/bin/python manage.py runserver      # http://127.0.0.1:8000
```
Without `DATABASE_URL`, the app uses a local SQLite file. Set `DATABASE_URL=postgres://…` to use PostgreSQL.

### Tests
```bash
.venv/bin/pytest                # unit + HTTP tests on SQLite (PostgreSQL-only tests are skipped)
scripts/pgtest.sh               # full suite, including the threaded concurrency tests, on a throwaway local PostgreSQL 16
```
`scripts/pgtest.sh` needs Homebrew `postgresql@16` (or set `PGBIN`). It creates `.pgtest/` (git-ignored), starts PostgreSQL on port 54329, runs the tests, and stops it again.

---

## 3. Deployment (Render)

`render.yaml` defines a free PostgreSQL database (`hrms-db`) and a free Python web service (`hrms-leave`).
1. Render Dashboard → **New → Blueprint** → choose this repository.
2. When prompted, enter **`DEMO_PASSWORD`** (8 or more characters). `SECRET_KEY` is generated automatically.
3. Apply. The build (`build.sh`) installs dependencies and collects static files. On each start, `start.sh` runs migrations, seeds demo data **only if the database is empty**, and starts gunicorn. Running these at startup rather than during the build means they never depend on the database being reachable while the app is building. Every push to `main` redeploys.

### Environment variables
| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection string (from the Render database) |
| `SECRET_KEY` | Django secret (generated by Render) |
| `DEBUG` | `false` in production |
| `APP_TIMEZONE` | Organization time zone for "today" (default `Asia/Kolkata`) |
| `DEMO_PASSWORD` | Password for the seeded demo accounts |
| `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` | Optional extra hosts. The Render hostname is added automatically |

### Free-plan limitations (verified against Render's documentation, Dec 2026)
- The web service **sleeps after 15 minutes idle**, and the first request takes **about a minute** to wake it. Open the URL a minute before a demo.
- **Free PostgreSQL expires 30 days after creation.** There is a 14-day grace period to upgrade, then it is deleted. 1 GB storage, no backups.
  **Expiry date of the current database: see the Render dashboard (creation date + 30 days).**
- Recovery or extension: upgrade the database to a paid plan in the dashboard (keeps the data), **or** create a new free database, point `DATABASE_URL` at it, and redeploy. The build re-runs migrations and re-seeds the demo data.

---

## 4. Project layout
```
config/      settings (environment-driven), urls, wsgi
accounts/    User (email login, role, department, manager), Department, login/logout
leave/       models · calendar.py (working days) · services.py (the leave engine: the only code that
             changes balances) · selectors.py (role-scoped queries) · forms · views (employee/team/hr)
templates/   Bootstrap templates per portal    static/  CSS, JS, vendored Bootstrap
tests/       engine, HTTP/authorization, PostgreSQL concurrency
```
