import datetime as dt
import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase
from freezegun import freeze_time
from rest_framework_simplejwt.tokens import AccessToken

from .models import Department, Employee, PassEvent, Terminal
from .tz_helpers import T

DAILY = "/api/attendance/daily"
MONTHLY = "/api/attendance/monthly"

LONG_AGO = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)


def bearer(user):
    """Authorization sarlavhasi uchun qiymat: 'Bearer <access token>'.

    Testlar freeze_time bilan soatni siljitadi, shuning uchun token har qanday
    sanada yaroqli bo'lishi kerak: yaratilish vaqti 2000-yil, muddati 200 yil.
    """
    token = AccessToken.for_user(user)
    token.set_iat(at_time=LONG_AGO)
    token.set_exp(from_time=LONG_AGO, lifetime=dt.timedelta(days=365 * 200))
    return f"Bearer {token}"


class ReportBase(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_user(
            "admin", password="parol-12345", is_staff=True
        )
        # Barcha so'rovlar admin tokeni bilan ketadi
        self.client.defaults["HTTP_AUTHORIZATION"] = bearer(self.admin)

        self.dep = Department.objects.create(name="IT")
        self.dep2 = Department.objects.create(name="HR")
        self.term = Terminal.objects.create(
            serial="T1", name="Main", direction="both", secret="s"
        )
        self.emp = self.make_employee("1001", self.dep)

    def make_employee(self, no, dep, active=True):
        return Employee.objects.create(
            employee_no=no, full_name=f"Emp {no}", department=dep, is_active=active
        )

    def add(self, emp, at, direction, result="allowed", cancelled_at=None):
        return PassEvent.objects.create(
            terminal=self.term,
            employee=emp,
            employee_no=emp.employee_no,
            event_id=uuid.uuid4(),
            occurred_at=T(at),
            direction=direction,
            result=result,
            deny_reason="" if result == "allowed" else "outside_schedule",
            cancelled_at=cancelled_at,
        )

    def add_all(self, emp, events):
        for at, direction in events:
            self.add(emp, at, direction)

    def daily(self, day, **params):
        r = self.client.get(DAILY, {"date": day, **params})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["results"]

    def monthly(self, month, **params):
        r = self.client.get(MONTHLY, {"month": month, **params})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["results"]


class DailyReportTests(ReportBase):
    def test_example_f_denied_event_is_ignored(self):
        self.add(self.emp, "12-04 08:40", "in", result="denied")
        self.add(self.emp, "12-04 08:41", "in")
        self.add(self.emp, "12-04 17:00", "out")
        with freeze_time("2026-12-20 00:00:00"):
            [row] = self.daily("2026-12-04")
        self.assertEqual(row["first_in"], "2026-12-04T08:41:00+05:00")
        self.assertEqual(row["worked_minutes"], 499)
        self.assertEqual(row["status"], "present")

    def test_inside_today_then_missing_out_later(self):
        self.add_all(
            self.emp,
            [("12-04 09:15", "in"), ("12-04 12:00", "out"), ("12-04 12:40", "in")],
        )
        with freeze_time("2026-12-04 10:00:00"):  # UTC; Toshkentda 15:00
            [row] = self.daily("2026-12-04")
        self.assertEqual(row["status"], "inside")
        self.assertEqual(row["worked_minutes"], 165)

        with freeze_time("2026-12-05 00:00:00"):  # Toshkentda 05:00, 16 soatdan ko'p
            [row] = self.daily("2026-12-04")
        self.assertEqual(row["status"], "missing_out")

    def test_cancelled_event_is_excluded_and_pairs_recomputed(self):
        # A misoli, 13:00 dagi chiqish bekor qilingan
        self.add(self.emp, "12-04 08:50", "in")
        self.add(self.emp, "12-04 13:00", "out", cancelled_at=T("12-04 13:05"))
        self.add(self.emp, "12-04 14:00", "in")
        self.add(self.emp, "12-04 18:10", "out")
        with freeze_time("2026-12-20 00:00:00"):
            [row] = self.daily("2026-12-04")
        # 14:00 dagi kirish e'tiborsiz qoladi, yagona juft 08:50 -> 18:10
        self.assertEqual(row["worked_minutes"], 560)
        self.assertEqual(row["status"], "present")

    def test_inactive_employee_not_in_report(self):
        other = self.make_employee("2000", self.dep, active=False)
        self.add_all(other, [("12-04 09:00", "in"), ("12-04 18:00", "out")])
        with freeze_time("2026-12-20 00:00:00"):
            rows = self.daily("2026-12-04")
        self.assertEqual([r["employee_no"] for r in rows], ["1001"])

    def test_department_filter(self):
        other = self.make_employee("3000", self.dep2)
        self.add_all(other, [("12-04 09:00", "in"), ("12-04 18:00", "out")])
        with freeze_time("2026-12-20 00:00:00"):
            rows = self.daily("2026-12-04", department=self.dep2.id)
        self.assertEqual([r["employee_no"] for r in rows], ["3000"])

    def test_validation(self):
        self.assertEqual(self.client.get(DAILY).status_code, 400)
        self.assertEqual(self.client.get(DAILY, {"date": "bad"}).status_code, 400)
        self.assertEqual(
            self.client.get(DAILY, {"date": "2026-12-04", "department": "x"}).status_code, 400
        )

    def test_query_count_does_not_grow_with_employees(self):
        # 3 ta so'rov: 1 ta JWT foydalanuvchini o'qiydi + 2 ta hisobot uchun
        self.add_all(self.emp, [("12-04 09:00", "in"), ("12-04 18:00", "out")])
        with freeze_time("2026-12-20 00:00:00"):
            with self.assertNumQueries(3):
                self.daily("2026-12-04")

            for i in range(30):
                e = self.make_employee(f"2{i:03d}", self.dep)
                self.add_all(e, [("12-04 09:00", "in"), ("12-04 18:00", "out")])

            with self.assertNumQueries(3):  # 31 xodim bo'lsa ham xuddi shu son
                rows = self.daily("2026-12-04")
        self.assertEqual(len(rows), 31)


class MonthlyReportTests(ReportBase):
    def test_monthly_totals(self):
        self.add_all(self.emp, [
            ("12-04 08:50", "in"), ("12-04 13:00", "out"),
            ("12-04 14:00", "in"), ("12-04 18:10", "out"),   # 500 daq
            ("12-05 09:30", "in"), ("12-05 12:00", "out"),   # 150 daq, kechikkan
            ("12-08 08:00", "in"),                           # chiqishsiz
            ("12-09 09:00", "in"), ("12-09 18:00", "out"),   # 540 daq
        ])
        with freeze_time("2026-12-20 00:00:00"):
            [row] = self.monthly("2026-12")
        self.assertEqual(row["worked_minutes"], 500 + 150 + 540)
        self.assertEqual(row["days_present"], 4)
        self.assertEqual(row["days_late"], 1)
        self.assertEqual(row["days_missing_out"], 1)

    def test_night_shift_belongs_to_previous_month(self):
        self.add_all(self.emp, [("11-30 22:00", "in"), ("12-01 06:00", "out")])
        with freeze_time("2026-12-20 00:00:00"):
            [dec] = self.monthly("2026-12")
            [nov] = self.monthly("2026-11")
        self.assertEqual((dec["worked_minutes"], dec["days_present"]), (0, 0))
        self.assertEqual((nov["worked_minutes"], nov["days_present"]), (480, 1))

    def test_employee_without_events_has_zeros(self):
        with freeze_time("2026-12-20 00:00:00"):
            [row] = self.monthly("2026-12")
        self.assertEqual(
            (row["worked_minutes"], row["days_present"], row["days_late"], row["days_missing_out"]),
            (0, 0, 0, 0),
        )

    def test_validation(self):
        for bad in ["", "2026", "2026-13", "2026-12-04", "abc"]:
            with self.subTest(month=bad):
                self.assertEqual(self.client.get(MONTHLY, {"month": bad}).status_code, 400)

    def test_query_count_does_not_grow_with_employees(self):
        self.add_all(self.emp, [("12-04 09:00", "in"), ("12-04 18:00", "out")])
        with freeze_time("2026-12-20 00:00:00"):
            with self.assertNumQueries(3):
                self.monthly("2026-12")
            for i in range(30):
                e = self.make_employee(f"2{i:03d}", self.dep)
                self.add_all(e, [("12-04 09:00", "in"), ("12-04 18:00", "out")])
            with self.assertNumQueries(3):
                rows = self.monthly("2026-12")
        self.assertEqual(len(rows), 31)