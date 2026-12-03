import datetime as dt
import uuid

from django.test import TestCase

from .models import AccessGrant, Department, Employee, PassEvent, Terminal
from .services import process_batch

TZ = dt.timezone(dt.timedelta(hours=5))
NOW = dt.datetime(2026, 12, 4, 10, 0, tzinfo=TZ)  # juma


def ev(employee_no="1001", at="2026-12-04T09:00:00+05:00", direction=None, event_id=None):
    data = {
        "event_id": str(event_id or uuid.uuid4()),
        "employee_no": employee_no,
        "occurred_at": at,
    }
    if direction:
        data["direction"] = direction
    return data


class BaseTest(TestCase):
    def setUp(self):
        self.dep = Department.objects.create(name="IT")
        self.emp = Employee.objects.create(
            employee_no="1001", full_name="Ali", department=self.dep
        )
        self.term = Terminal.objects.create(
            serial="T1", name="Main", direction="in", secret="s"
        )
        self.grant = AccessGrant.objects.create(employee=self.emp, terminal=self.term)

    def run_events(self, *events, terminal=None):
        return process_batch(terminal or self.term, list(events), now=NOW)


class RuleTests(BaseTest):
    def test_allowed(self):
        e = ev()
        [r] = self.run_events(e)
        self.assertEqual(
            r, {"event_id": e["event_id"], "status": "saved", "result": "allowed"}
        )

    def test_employee_not_found(self):
        [r] = self.run_events(ev(employee_no="9999"))
        self.assertEqual(r["result"], "denied")
        self.assertEqual(r["deny_reason"], "employee_not_found")
        saved = PassEvent.objects.get()
        self.assertIsNone(saved.employee)
        self.assertEqual(saved.employee_no, "9999")

    def test_employee_inactive(self):
        self.emp.is_active = False
        self.emp.save()
        [r] = self.run_events(ev())
        self.assertEqual(r["deny_reason"], "employee_inactive")

    def test_no_access(self):
        self.grant.delete()
        [r] = self.run_events(ev())
        self.assertEqual(r["deny_reason"], "no_access")

    def test_rule_order_inactive_before_no_access(self):
        self.grant.delete()
        self.emp.is_active = False
        self.emp.save()
        [r] = self.run_events(ev())
        self.assertEqual(r["deny_reason"], "employee_inactive")

    def test_outside_schedule_weekday(self):
        self.grant.weekdays = [1, 2, 3, 4]  # juma yo'q
        self.grant.save()
        [r] = self.run_events(ev())
        self.assertEqual(r["deny_reason"], "outside_schedule")

    def test_outside_schedule_hours(self):
        self.grant.time_from = dt.time(9, 0)
        self.grant.time_to = dt.time(18, 0)
        self.grant.save()
        [early, ok] = self.run_events(
            ev(at="2026-12-04T08:57:00+05:00"),
            ev(at="2026-12-04T09:30:00+05:00"),
        )
        self.assertEqual(early["deny_reason"], "outside_schedule")
        self.assertEqual(ok["result"], "allowed")

    def test_outside_schedule_uses_tashkent_time(self):
        self.grant.time_from = dt.time(9, 0)
        self.grant.time_to = dt.time(18, 0)
        self.grant.save()
        # 03:00 UTC = 08:00 Toshkent, 04:30 UTC = 09:30 Toshkent
        [early, ok] = self.run_events(
            ev(at="2026-12-04T03:00:00+00:00"),
            ev(at="2026-12-04T04:30:00+00:00"),
        )
        self.assertEqual(early["deny_reason"], "outside_schedule")
        self.assertEqual(ok["result"], "allowed")

    def test_overnight_window(self):
        self.grant.time_from = dt.time(22, 0)
        self.grant.time_to = dt.time(6, 0)
        self.grant.save()
        # Hammasi NOW (04-dekabr 10:00) dan oldin
        [late, early, day] = self.run_events(
            ev(at="2026-12-03T23:00:00+05:00"),
            ev(at="2026-12-04T05:00:00+05:00"),
            ev(at="2026-12-03T12:00:00+05:00"),
        )
        self.assertEqual(late["result"], "allowed")
        self.assertEqual(early["result"], "allowed")
        self.assertEqual(day["deny_reason"], "outside_schedule")


class RepeatPassTests(BaseTest):
    def test_second_within_60s_denied(self):
        a, b = self.run_events(
            ev(at="2026-12-04T09:00:00+05:00"),
            ev(at="2026-12-04T09:00:30+05:00"),
        )
        self.assertEqual(a["result"], "allowed")
        self.assertEqual(b["deny_reason"], "repeat_pass")

    def test_after_60s_allowed(self):
        a, b = self.run_events(
            ev(at="2026-12-04T09:00:00+05:00"),
            ev(at="2026-12-04T09:01:01+05:00"),
        )
        self.assertEqual(b["result"], "allowed")

    def test_out_of_order_in_one_batch(self):
        # Kechroq hodisa avval keladi, lekin occurred_at bo'yicha tartiblanadi.
        later, earlier = self.run_events(
            ev(at="2026-12-04T09:00:30+05:00"),
            ev(at="2026-12-04T09:00:00+05:00"),
        )
        self.assertEqual(earlier["result"], "allowed")
        self.assertEqual(later["deny_reason"], "repeat_pass")

    def test_late_arriving_earlier_event_across_requests(self):
        # Avval 09:00:30 saqlangan. Keyin 09:00:00 kechikib keladi.
        # U o'zidan OLDIN allowed o'tish yo'q, shuning uchun allowed (README'da yoziladi).
        [first] = self.run_events(ev(at="2026-12-04T09:00:30+05:00"))
        [late] = self.run_events(ev(at="2026-12-04T09:00:00+05:00"))
        self.assertEqual(first["result"], "allowed")
        self.assertEqual(late["result"], "allowed")

    def test_other_direction_not_counted(self):
        both = Terminal.objects.create(
            serial="T2", name="Gate", direction="both", secret="s"
        )
        AccessGrant.objects.create(employee=self.emp, terminal=both)
        a, b = self.run_events(
            ev(at="2026-12-04T09:00:00+05:00", direction="in"),
            ev(at="2026-12-04T09:00:10+05:00", direction="out"),
            terminal=both,
        )
        self.assertEqual(a["result"], "allowed")
        self.assertEqual(b["result"], "allowed")


class DuplicateTests(BaseTest):
    def test_duplicate_returns_first_result(self):
        e = ev()
        [first] = self.run_events(e)
        [second] = self.run_events(e)
        self.assertEqual(first["status"], "saved")
        self.assertEqual(second["status"], "duplicate")
        self.assertEqual(second["result"], "allowed")
        self.assertEqual(PassEvent.objects.count(), 1)

    def test_duplicate_of_denied_keeps_reason(self):
        e = ev(employee_no="9999")
        self.run_events(e)
        [again] = self.run_events(e)
        self.assertEqual(again["status"], "duplicate")
        self.assertEqual(again["result"], "denied")
        self.assertEqual(again["deny_reason"], "employee_not_found")

    def test_same_event_id_other_terminal_is_not_duplicate(self):
        other = Terminal.objects.create(
            serial="T3", name="Side", direction="in", secret="s"
        )
        AccessGrant.objects.create(employee=self.emp, terminal=other)
        e = ev()
        [a] = self.run_events(e)
        [b] = self.run_events(e, terminal=other)
        self.assertEqual(a["status"], "saved")
        self.assertEqual(b["status"], "saved")


class ValidationTests(BaseTest):
    def test_future_over_5_minutes_rejected(self):
        at = (NOW + dt.timedelta(minutes=6)).isoformat()
        [r] = self.run_events(ev(at=at))
        self.assertEqual(r["status"], "rejected")
        self.assertEqual(r["error"], "occurred_at_in_future")
        self.assertEqual(PassEvent.objects.count(), 0)

    def test_future_within_5_minutes_ok(self):
        at = (NOW + dt.timedelta(minutes=4)).isoformat()
        [r] = self.run_events(ev(at=at))
        self.assertEqual(r["status"], "saved")

    def test_older_than_30_days_rejected(self):
        at = (NOW - dt.timedelta(days=31)).isoformat()
        [r] = self.run_events(ev(at=at))
        self.assertEqual(r["error"], "occurred_at_too_old")

    def test_naive_datetime_rejected(self):
        [r] = self.run_events(ev(at="2026-12-04T09:00:00"))
        self.assertEqual(r["error"], "occurred_at_no_timezone")

    def test_bad_event_does_not_stop_batch(self):
        good = ev()
        bad = ev(at="2026-12-04T09:00:00")
        r1, r2 = self.run_events(bad, good)
        self.assertEqual(r1["status"], "rejected")
        self.assertEqual(r2["status"], "saved")

    def test_both_terminal_requires_direction(self):
        both = Terminal.objects.create(
            serial="T2", name="Gate", direction="both", secret="s"
        )
        AccessGrant.objects.create(employee=self.emp, terminal=both)
        missing, ok = self.run_events(
            ev(), ev(at="2026-12-04T09:05:00+05:00", direction="out"), terminal=both
        )
        self.assertEqual(missing["status"], "rejected")
        self.assertEqual(ok["status"], "saved")
        self.assertEqual(PassEvent.objects.get().direction, "out")

    def test_in_terminal_ignores_request_direction(self):
        self.run_events(ev(direction="out"))
        self.assertEqual(PassEvent.objects.get().direction, "in")