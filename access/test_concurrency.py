import datetime as dt
import threading
import uuid

from django.db import connections
from django.test import TransactionTestCase

from .models import AccessGrant, Department, Employee, PassEvent, Terminal
from .services import process_batch

TZ = dt.timezone(dt.timedelta(hours=5))
NOW = dt.datetime(2026, 12, 4, 10, 0, tzinfo=TZ)


class ParallelDuplicateTests(TransactionTestCase):
    def setUp(self):
        dep = Department.objects.create(name="IT")
        emp = Employee.objects.create(
            employee_no="1001", full_name="Ali", department=dep
        )
        self.term = Terminal.objects.create(
            serial="T1", name="Main", direction="in", secret="s"
        )
        AccessGrant.objects.create(employee=emp, terminal=self.term)

    def race(self, employee_no):
        event = {
            "event_id": str(uuid.uuid4()),
            "employee_no": employee_no,
            "occurred_at": "2026-12-04T09:00:00+05:00",
        }
        barrier = threading.Barrier(2)
        results, errors = [], []

        def worker():
            try:
                barrier.wait()  # ikkalasi bir vaqtda boshlaydi
                results.extend(process_batch(self.term, [event], now=NOW))
            except Exception as exc:  # 500 bo'lmasligi kerak
                errors.append(exc)
            finally:
                connections.close_all()

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        self.assertEqual(sorted(r["status"] for r in results), ["duplicate", "saved"])
        self.assertEqual(results[0]["result"], results[1]["result"])
        self.assertEqual(PassEvent.objects.count(), 1)

    def test_same_event_known_employee(self):
        # Xodim qatoridagi qulf ikkinchi so'rovni kutdiradi.
        self.race("1001")

    def test_same_event_unknown_employee(self):
        # Qulf yo'q: yagona qo'riqchi UniqueConstraint + IntegrityError ushlash.
        self.race("9999")