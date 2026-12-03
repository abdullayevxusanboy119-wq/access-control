import datetime as dt

from django.test import SimpleTestCase

from .attendance import day_summary
from .tz_helpers import D, T, fmt

NOW = T("12-20 12:00")  # hisobot o'tmishdagi sana uchun olinadi

# (misol, hodisalar, qaysi kun, work_start, kutilgan: first_in, last_out, worked, status, is_late)
CASES = [
    ("A", [("12-04 08:50", "in"), ("12-04 13:00", "out"), ("12-04 14:00", "in"), ("12-04 18:10", "out")],
     "12-04", "09:00", ("12-04 08:50", "12-04 18:10", 500, "present", False)),
    ("B", [("12-04 09:15", "in"), ("12-04 12:00", "out"), ("12-04 12:40", "in")],
     "12-04", "09:00", ("12-04 09:15", "12-04 12:00", 165, "missing_out", True)),
    ("C", [("12-04 08:00", "in"), ("12-04 08:05", "in"), ("12-04 17:00", "out")],
     "12-04", "09:00", ("12-04 08:00", "12-04 17:00", 540, "present", False)),
    ("D", [("12-04 07:30", "out"), ("12-04 09:00", "in"), ("12-04 18:00", "out")],
     "12-04", "09:00", ("12-04 09:00", "12-04 18:00", 540, "present", False)),
    ("E", [], "12-04", "09:00", (None, None, 0, "absent", False)),
    # F: 08:40 denied hodisa DB qatlamida filtrlanadi (test_attendance_api.py), bu yerga allowedlar keladi
    ("F", [("12-04 08:41", "in"), ("12-04 17:00", "out")],
     "12-04", "09:00", ("12-04 08:41", "12-04 17:00", 499, "present", False)),
    ("G-12-04", [("12-04 22:00", "in"), ("12-05 06:00", "out")],
     "12-04", "22:00", ("12-04 22:00", "12-05 06:00", 480, "present", False)),
    ("G-12-05", [("12-04 22:00", "in"), ("12-05 06:00", "out")],
     "12-05", "22:00", (None, None, 0, "absent", False)),
    ("H-12-04", [("12-04 08:00", "in"), ("12-05 09:00", "in"), ("12-05 18:00", "out")],
     "12-04", "09:00", ("12-04 08:00", None, 0, "missing_out", False)),
    ("H-12-05", [("12-04 08:00", "in"), ("12-05 09:00", "in"), ("12-05 18:00", "out")],
     "12-05", "09:00", ("12-05 09:00", "12-05 18:00", 540, "present", False)),
    ("I", [("12-04 00:30", "in"), ("12-04 08:30", "out")],
     "12-04", "09:00", ("12-04 00:30", "12-04 08:30", 480, "present", False)),
]


def summary(events, day, work_start="09:00", now=NOW):
    hh, mm = map(int, work_start.split(":"))
    return day_summary([(T(a), d) for a, d in events], D(day), dt.time(hh, mm), now)


class SpecExamplesTests(SimpleTestCase):
    def test_all_examples(self):
        for name, events, day, work_start, expected in CASES:
            with self.subTest(example=name):
                s = summary(events, day, work_start)
                got = (
                    fmt(s["first_in"]),
                    fmt(s["last_out"]),
                    s["worked_minutes"],
                    s["status"],
                    s["is_late"],
                )
                self.assertEqual(got, expected)


class EdgeCaseTests(SimpleTestCase):
    def test_out_exactly_16h_after_in_pairs(self):
        s = summary([("12-04 08:00", "in"), ("12-05 00:00", "out")], "12-04")
        self.assertEqual((s["status"], s["worked_minutes"]), ("present", 960))

    def test_out_after_16h_closes_in_and_is_ignored(self):
        s = summary([("12-04 08:00", "in"), ("12-05 00:01", "out")], "12-04")
        self.assertEqual((s["status"], s["worked_minutes"], s["last_out"]), ("missing_out", 0, None))

    def test_inside_until_16h_then_missing_out(self):
        events = [("12-04 09:15", "in"), ("12-04 12:00", "out"), ("12-04 12:40", "in")]
        for now, status in [
            ("12-04 15:00", "inside"),
            ("12-05 04:40", "inside"),  # aynan 16 soat
            ("12-05 04:41", "missing_out"),
        ]:
            with self.subTest(now=now):
                s = summary(events, "12-04", now=T(now))
                self.assertEqual(s["status"], status)
                self.assertEqual(s["worked_minutes"], 165)

    def test_is_late_is_strictly_after_work_start(self):
        for at, late in [("12-04 09:00", False), ("12-04 09:01", True)]:
            with self.subTest(first_in=at):
                s = summary([(at, "in"), ("12-04 18:00", "out")], "12-04")
                self.assertEqual(s["is_late"], late)