import datetime as dt
import uuid

from django.test import TestCase
from freezegun import freeze_time

from .models import AccessGrant, PassEvent
from .services import ParsedEvent, process_event
from .test_attendance_api import ReportBase
from .tz_helpers import T


def cancel_url(pk):
    return f"/api/events/{pk}/cancel"


class CancelEventTests(ReportBase):
    def cancel(self, pk, reason):
        return self.client.post(
            cancel_url(pk), {"reason": reason}, content_type="application/json"
        )

    def test_cancel_marks_event_and_strips_reason(self):
        event = self.add(self.emp, "12-04 09:00", "in")
        with freeze_time("2026-12-04 10:00:00"):
            r = self.cancel(event.pk, "  Xato o'tish  ")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(
            r.json(), {"id": event.pk, "cancelled": True, "already": False}
        )
        event.refresh_from_db()
        self.assertEqual(
            event.cancelled_at, dt.datetime(2026, 12, 4, 10, 0, tzinfo=dt.timezone.utc)
        )
        self.assertEqual(event.cancel_reason, "Xato o'tish")

    def test_second_cancel_is_already_and_keeps_first_reason(self):
        event = self.add(self.emp, "12-04 09:00", "in")
        with freeze_time("2026-12-04 10:00:00"):
            self.cancel(event.pk, "birinchi")
        with freeze_time("2026-12-04 11:00:00"):
            r = self.cancel(event.pk, "ikkinchi")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(
            r.json(), {"id": event.pk, "cancelled": True, "already": True}
        )
        event.refresh_from_db()
        self.assertEqual(
            event.cancelled_at, dt.datetime(2026, 12, 4, 10, 0, tzinfo=dt.timezone.utc)
        )
        self.assertEqual(event.cancel_reason, "birinchi")

    def test_reason_is_required(self):
        event = self.add(self.emp, "12-04 09:00", "in")
        for bad in ["", "   ", None, 123]:
            with self.subTest(reason=bad):
                r = self.cancel(event.pk, bad)
                self.assertEqual(r.status_code, 400)
                self.assertEqual(r.json(), {"error": "reason_required"})
        # reason kaliti umuman yo'q
        r = self.client.post(cancel_url(event.pk), {}, content_type="application/json")
        self.assertEqual(r.status_code, 400)
        event.refresh_from_db()
        self.assertIsNone(event.cancelled_at)

    def test_unknown_event_is_404(self):
        r = self.cancel(999999, "sabab")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json(), {"error": "event_not_found"})

    def test_cancel_recomputes_daily_report(self):
        self.add(self.emp, "12-04 08:50", "in")
        out_event = self.add(self.emp, "12-04 13:00", "out")
        self.add(self.emp, "12-04 14:00", "in")
        self.add(self.emp, "12-04 18:10", "out")
        with freeze_time("2026-12-20 00:00:00"):
            [before] = self.daily("2026-12-04")
            self.assertEqual(before["worked_minutes"], 500)  # ikkita juft

            self.assertEqual(self.cancel(out_event.pk, "xato chiqish").status_code, 200)

            [after] = self.daily("2026-12-04")
        # 14:00 dagi kirish e'tiborsiz qoladi, yagona juft 08:50 -> 18:10
        self.assertEqual(after["worked_minutes"], 560)
        self.assertEqual(after["status"], "present")


class CancelRepeatPassTests(TestCase):
    """Bekor qilingan o'tish endi repeat_pass qoidasini keltirib chiqarmaydi."""

    def setUp(self):
        from .models import Department, Employee, Terminal

        dep = Department.objects.create(name="IT")
        self.term = Terminal.objects.create(
            serial="T1", name="Main", direction="both", secret="s"
        )
        self.emp = Employee.objects.create(
            employee_no="1001", full_name="Emp 1001", department=dep
        )
        # Vaqt va kun bo'yicha cheklovsiz ruxsat
        AccessGrant.objects.create(employee=self.emp, terminal=self.term)
        self.now = T("12-04 09:10")

    def send(self, at):
        ev = ParsedEvent(uuid.uuid4(), "1001", at, "in")
        return process_event(self.term, ev, self.now)

    def test_cancelled_pass_does_not_trigger_repeat(self):
        base = T("12-04 09:00")

        first = self.send(base)
        self.assertEqual((first["status"], first["result"]), ("saved", "allowed"))

        second = self.send(base + dt.timedelta(seconds=30))
        self.assertEqual(second["result"], "denied")
        self.assertEqual(second["deny_reason"], "repeat_pass")

        first_obj = PassEvent.objects.get(event_id=first["event_id"])
        r = self.client.post(
            cancel_url(first_obj.pk),
            {"reason": "tasodifiy o'tish"},
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)

        third = self.send(base + dt.timedelta(seconds=40))
        self.assertEqual(third["result"], "allowed")