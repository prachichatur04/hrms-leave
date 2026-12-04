"""Create a sample organization for demonstration (report §6: sample records + demo logins).

All names, entitlements and holidays are illustrative sample data, not client policy.
Usage:  python manage.py seed_demo [--if-empty]
The password for every demo account comes from the DEMO_PASSWORD environment variable.
"""
import os
from datetime import date, timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import Department, User
from leave import services
from leave.calendar import today, working_days
from leave.models import LeaveAction, LeaveBalance, LeaveRequest, LeaveType
from leave.models import Holiday

DOMAIN = "example.com"


def next_workday(d: date, holidays: set[date]) -> date:
    while d.weekday() >= 5 or d in holidays:
        d += timedelta(days=1)
    return d


class Command(BaseCommand):
    help = "Seed demo departments, employees, leave types, holidays, balances and requests."

    def add_arguments(self, parser):
        parser.add_argument("--if-empty", action="store_true", help="Do nothing if any user already exists.")

    def handle(self, *args, **options):
        if options["if_empty"] and User.objects.exists():
            self.stdout.write("Users already exist; skipping demo seed.")
            return
        password = os.environ.get("DEMO_PASSWORD", "")
        if len(password) < 8:
            # Don't block app startup; just skip seeding until a password is configured.
            self.stderr.write("DEMO_PASSWORD is not set (min 8 characters); skipping demo data.")
            return
        with transaction.atomic():
            self._seed(password)
        self.stdout.write(self.style.SUCCESS("Demo data created. Logins: hr@, manager@, employee@" + DOMAIN))

    # ------------------------------------------------------------------
    def _seed(self, password):
        t = today()
        year = t.year

        depts = {n: Department.objects.create(name=n) for n in ["Engineering", "Sales", "Operations", "Human Resources"]}

        types = [
            LeaveType.objects.create(name="Casual Leave", code="CL", annual_entitlement=12, is_paid=True),
            LeaveType.objects.create(name="Sick Leave", code="SL", annual_entitlement=10, is_paid=True),
            LeaveType.objects.create(name="Annual Leave", code="AL", annual_entitlement=18, is_paid=True),
            LeaveType.objects.create(name="Unpaid Leave", code="UL", annual_entitlement=0, is_paid=False),
        ]
        cl, sl, al, ul = types

        for y in (year, year + 1):
            for m, d, name in [(1, 26, "Republic Day"), (5, 1, "Labour Day"), (8, 15, "Independence Day"),
                               (10, 2, "Gandhi Jayanti"), (12, 25, "Christmas Day")]:
                Holiday.objects.create(date=date(y, m, d), name=name)
        hols = set(Holiday.objects.values_list("date", flat=True))

        def mk(code, email, first, last, role, dept, manager=None, designation=""):
            return User.objects.create_user(
                email=f"{email}@{DOMAIN}", password=password, employee_code=code, first_name=first,
                last_name=last, role=role, department=depts[dept], manager=manager, designation=designation,
            )

        R = User.Role
        hr = mk("E001", "hr", "Meera", "Iyer", R.HR, "Human Resources", designation="HR Manager")
        hr2 = mk("E002", "hr2", "Farhan", "Ali", R.HR, "Human Resources", hr, "HR Executive")
        mgr = mk("E003", "manager", "Rahul", "Verma", R.MANAGER, "Engineering", hr, "Engineering Manager")
        mgr2 = mk("E004", "manager2", "Sneha", "Kulkarni", R.MANAGER, "Sales", hr, "Sales Manager")
        mgr3 = mk("E005", "manager3", "Vikram", "Rao", R.MANAGER, "Operations", hr, "Operations Manager")
        emp = mk("E006", "employee", "Arjun", "Mehta", R.EMPLOYEE, "Engineering", mgr, "Software Engineer")
        divya = mk("E007", "divya", "Divya", "Nair", R.EMPLOYEE, "Engineering", mgr, "QA Engineer")
        rohan = mk("E008", "rohan", "Rohan", "Gupta", R.EMPLOYEE, "Engineering", mgr, "Software Engineer")
        neha = mk("E009", "neha", "Neha", "Joshi", R.EMPLOYEE, "Sales", mgr2, "Account Executive")
        aman = mk("E010", "aman", "Aman", "Shah", R.EMPLOYEE, "Sales", mgr2, "Sales Associate")
        kiran = mk("E011", "kiran", "Kiran", "Patil", R.EMPLOYEE, "Operations", mgr3, "Operations Analyst")
        pooja = mk("E012", "pooja", "Pooja", "Reddy", R.EMPLOYEE, "Operations", mgr3, "Logistics Coordinator")

        services.allocate(hr, year)
        services.allocate(hr, year + 1)

        # ---- historical records (past dates; written directly, balances kept consistent)
        def past(employee, lt, start, end, status, decider, comment=""):
            days = working_days(start, end)
            if days == 0 or start.year != year or start >= t:
                return
            r = LeaveRequest.objects.create(
                employee=employee, leave_type=lt, is_paid=lt.is_paid, start_date=start, end_date=end,
                working_days=days, year=start.year, reason="Personal", status=status, decided_by=decider,
                decided_at=timezone.now(), decision_comment=comment,
            )
            LeaveAction.objects.create(request=r, action="SUBMITTED", from_status="", to_status="PENDING", actor=employee)
            LeaveAction.objects.create(request=r, action=status, from_status="PENDING", to_status=status, actor=decider, comment=comment)
            if lt.is_paid and status == LeaveRequest.Status.APPROVED:
                b = LeaveBalance.objects.get(user=employee, leave_type=lt, year=start.year)
                b.used += days
                b.save(update_fields=["used"])

        def ago(n):
            return next_workday(t - timedelta(days=n), hols)

        past(emp, cl, ago(60), ago(60) + timedelta(days=1), "APPROVED", mgr, "Enjoy!")
        past(divya, sl, ago(40), ago(40), "APPROVED", mgr)
        past(neha, al, ago(90), ago(90) + timedelta(days=2), "APPROVED", mgr2)
        past(pooja, cl, ago(30), ago(30), "REJECTED", mgr3, "Quarter-end inventory audit.")

        # ---- current / future requests through the real engine
        def wd(n):
            return next_workday(t + timedelta(days=n), hols)

        def apply(user, lt, start, end, reason):
            if start.year != end.year:
                end = date(start.year, 12, 31)
            return services.apply_leave(user, lt.pk, start, end, reason)

        jan = next_workday(date(year + 1, 1, 12), hols)

        r = apply(emp, cl, wd(7), wd(8), "Family function")                       # pending (manager queue)
        r = apply(divya, sl, wd(7), wd(7), "Medical appointment")                 # pending, same dates (availability)
        r = apply(emp, al, jan, jan + timedelta(days=4), "Vacation")              # approved (next year)
        services.decide(mgr, r.pk, True, "Approved — have a good break.")
        r = apply(rohan, cl, wd(3), wd(3), "Personal errand")                     # rejected
        services.decide(mgr, r.pk, False, "Sprint release that day; please pick another date.")
        r = apply(rohan, al, wd(10), wd(11), "Travel")                            # withdrawn
        services.withdraw(rohan, r.pk)
        r = apply(rohan, ul, jan + timedelta(days=14), jan + timedelta(days=15), "Extended travel")  # unpaid approved
        services.decide(mgr, r.pk, True, "")
        r = apply(neha, cl, wd(5), wd(5), "Bank work")                            # approved then cancelled
        services.decide(mgr2, r.pk, True, "")
        services.cancel(neha, r.pk)
        if t.weekday() < 5 and t not in hols:                                     # on leave today
            r = apply(aman, cl, t, t, "Personal")
            services.decide(mgr2, r.pk, True, "")
        r = apply(neha, al, wd(14), wd(16), "Wedding")                            # approved upcoming
        services.decide(mgr2, r.pk, True, "")
        apply(kiran, cl, wd(4), wd(4), "Home repairs")                            # pending -> HR fallback
        apply(mgr, cl, wd(9), wd(9), "Personal")                                  # manager's own -> HR (his manager)
        apply(hr, cl, wd(12), wd(12), "Personal")                                 # HR with no manager -> other HR

        # Deactivated manager: Kiran's and Pooja's requests now fall back to HR.
        mgr3.is_active = False
        mgr3.save(update_fields=["is_active"])
