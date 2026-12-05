import hashlib
import hmac
import json
import time
import uuid
from datetime import timedelta
from unittest.mock import patch

import fakeredis
import redis
from django.test import TestCase, override_settings
from django.utils import timezone
from freezegun import freeze_time
from kombu.exceptions import OperationalError

from .models import AccessGrant, Batch, Department, Employee, PassEvent, Terminal
from .tasks import process_batch_task

URL = "/api/terminal/events"
BATCH_URL = "/api/terminal/batches/{}"


def sign(secret, timestamp, body):
    return hmac.new(
        secret.encode(), str(timestamp).encode() + b"." + body, hashlib.sha256
    ).hexdigest()


def make_event(**extra):
    data = {
        "event_id": str(uuid.uuid4()),
        "employee_no": "1001",
        "occurred_at": (timezone.now() - timedelta(minutes=1)).isoformat(),
    }
    data.update(extra)
    return data


class ApiBase(TestCase):
    def setUp(self):
        # Haqiqiy Redis o'rniga soxta (har testda toza, alohida server).
        fake = fakeredis.FakeRedis(server=fakeredis.FakeServer())
        patcher = patch("access.ratelimit.get_redis", return_value=fake)
        patcher.start()
        self.addCleanup(patcher.stop)

        dep = Department.objects.create(name="IT")
        self.emp = Employee.objects.create(
            employee_no="1001", full_name="Ali", department=dep
        )
        self.term = Terminal.objects.create(
            serial="GS1", name="Main", direction="in", secret="top-secret"
        )
        AccessGrant.objects.create(employee=self.emp, terminal=self.term)

    def signed_headers(self, body, *, serial="GS1", secret="top-secret",
                       ts=None, signature=None):
        ts = int(time.time()) if ts is None else ts
        if signature is None:
            signature = sign(secret, ts, body)
        return {
            "HTTP_X_TERMINAL_SERIAL": serial,
            "HTTP_X_TIMESTAMP": str(ts),
            "HTTP_X_SIGNATURE": signature,
        }

    def post_events(self, events=None, *, serial="GS1", secret="top-secret",
                    ts=None, signature=None, body=None, headers=True):
        if body is None:
            body = json.dumps({"events": events}).encode()
        extra = {}
        if headers:
            extra = self.signed_headers(
                body, serial=serial, secret=secret, ts=ts, signature=signature
            )
        return self.client.post(
            URL, data=body, content_type="application/json", **extra
        )

    def get_batch(self, batch_id, *, serial="GS1", secret="top-secret", headers=True):
        # GET da tana bo'sh: imzo bo'sh baytlar ustidan hisoblanadi.
        extra = (
            self.signed_headers(b"", serial=serial, secret=secret) if headers else {}
        )
        return self.client.get(BATCH_URL.format(batch_id), **extra)

    def run_batch(self, events):
        """Yuboradi (202), paket natijasini olib qaytaradi. Testda Celery eager."""
        r = self.post_events(events)
        self.assertEqual(r.status_code, 202)
        g = self.get_batch(r.json()["batch_id"])
        self.assertEqual(g.status_code, 200)
        return g.json()


class SignatureTests(ApiBase):
    def test_valid_signature(self):
        e = make_event()
        r = self.post_events([e])
        self.assertEqual(r.status_code, 202)
        self.assertEqual(r.json()["status"], "queued")
        data = self.get_batch(r.json()["batch_id"]).json()
        self.assertEqual(
            data["results"],
            [{"event_id": e["event_id"], "status": "saved", "result": "allowed"}],
        )
        self.assertEqual(PassEvent.objects.count(), 1)

    def test_unknown_terminal_401(self):
        r = self.post_events([make_event()], serial="NOPE")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(PassEvent.objects.count(), 0)
        self.assertEqual(Batch.objects.count(), 0)

    def test_wrong_secret_401(self):
        r = self.post_events([make_event()], secret="other")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(PassEvent.objects.count(), 0)
        self.assertEqual(Batch.objects.count(), 0)

    def test_garbage_signature_401(self):
        r = self.post_events([make_event()], signature="zzz")
        self.assertEqual(r.status_code, 401)

    def test_missing_headers_401(self):
        r = self.post_events([make_event()], headers=False)
        self.assertEqual(r.status_code, 401)

    def test_tampered_body_401(self):
        signed_body = json.dumps({"events": [make_event()]}).encode()
        sig = sign("top-secret", int(time.time()), signed_body)
        other_body = json.dumps({"events": [make_event()]}).encode()
        r = self.post_events(body=other_body, signature=sig)
        self.assertEqual(r.status_code, 401)
        self.assertEqual(PassEvent.objects.count(), 0)

    def test_old_timestamp_401(self):
        r = self.post_events([make_event()], ts=int(time.time()) - 301)
        self.assertEqual(r.status_code, 401)

    def test_future_timestamp_401(self):
        r = self.post_events([make_event()], ts=int(time.time()) + 301)
        self.assertEqual(r.status_code, 401)

    def test_timestamp_within_window_ok(self):
        r = self.post_events([make_event()], ts=int(time.time()) - 200)
        self.assertEqual(r.status_code, 202)


class PayloadTests(ApiBase):
    def test_invalid_json_400(self):
        r = self.post_events(body=b"{not json")
        self.assertEqual(r.status_code, 400)

    def test_empty_events_400(self):
        r = self.post_events([])
        self.assertEqual(r.status_code, 400)

    def test_more_than_100_events_400(self):
        r = self.post_events([make_event() for _ in range(101)])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(PassEvent.objects.count(), 0)
        self.assertEqual(Batch.objects.count(), 0)

    def test_100_events_ok(self):
        data = self.run_batch([make_event() for _ in range(100)])
        self.assertEqual(data["status"], "done")
        self.assertEqual(len(data["results"]), 100)

    def test_duplicate_via_api(self):
        e = make_event()
        first = self.run_batch([e])["results"][0]
        second = self.run_batch([e])["results"][0]
        self.assertEqual(first["status"], "saved")
        self.assertEqual(second["status"], "duplicate")
        self.assertEqual(second["result"], first["result"])
        self.assertEqual(PassEvent.objects.count(), 1)


class BatchTests(ApiBase):
    def test_done_batch(self):
        e = make_event()
        data = self.run_batch([e])
        self.assertEqual(data["status"], "done")
        self.assertIn("batch_id", data)
        self.assertEqual(
            data["results"],
            [{"event_id": e["event_id"], "status": "saved", "result": "allowed"}],
        )

    def test_other_terminal_gets_404(self):
        Terminal.objects.create(
            serial="GS2", name="Second", direction="in", secret="other-secret"
        )
        r = self.post_events([make_event()])
        g = self.get_batch(r.json()["batch_id"], serial="GS2", secret="other-secret")
        self.assertEqual(g.status_code, 404)

    def test_unknown_batch_404(self):
        self.assertEqual(self.get_batch(uuid.uuid4()).status_code, 404)

    def test_not_uuid_404(self):
        extra = self.signed_headers(b"")
        r = self.client.get("/api/terminal/batches/abc", **extra)
        self.assertEqual(r.status_code, 404)

    def test_batch_without_signature_401(self):
        r = self.post_events([make_event()])
        g = self.get_batch(r.json()["batch_id"], headers=False)
        self.assertEqual(g.status_code, 401)

    def test_task_run_twice_is_safe(self):
        # Xabar navbatdan ikki marta kelsa ham hodisa ikki marta saqlanmaydi.
        r = self.post_events([make_event()])
        batch_id = r.json()["batch_id"]
        process_batch_task(batch_id)
        self.assertEqual(PassEvent.objects.count(), 1)
        self.assertEqual(Batch.objects.get(pk=batch_id).status, Batch.Status.DONE)

    def test_failed_batch(self):
        batch = Batch.objects.create(terminal=self.term, payload=[make_event()])
        with patch("access.tasks.process_batch", side_effect=RuntimeError("buzildi")):
            with self.assertRaises(RuntimeError):
                process_batch_task(str(batch.id))
        batch.refresh_from_db()
        self.assertEqual(batch.status, Batch.Status.FAILED)
        data = self.get_batch(batch.id).json()
        self.assertEqual(data["status"], "failed")
        self.assertEqual(data["error"], "processing_failed")

    def test_queue_unavailable_503(self):
        with patch("access.views.process_batch_task") as task:
            task.delay.side_effect = OperationalError("redis yo'q")
            r = self.post_events([make_event()])
        self.assertEqual(r.status_code, 503)
        self.assertEqual(Batch.objects.count(), 0)  # yetim paket qolmaydi


@override_settings(RATE_LIMIT_PER_MINUTE=3)
class RateLimitTests(ApiBase):
    @freeze_time("2026-12-04 10:00:30")
    def test_over_limit_429(self):
        for _ in range(3):
            self.assertEqual(self.post_events([make_event()]).status_code, 202)
        r = self.post_events([make_event()])
        self.assertEqual(r.status_code, 429)
        self.assertTrue(r.has_header("Retry-After"))
        self.assertEqual(Batch.objects.count(), 3)

    def test_limit_resets_next_minute(self):
        with freeze_time("2026-12-04 10:00:30") as ft:
            for _ in range(3):
                self.assertEqual(self.post_events([make_event()]).status_code, 202)
            self.assertEqual(self.post_events([make_event()]).status_code, 429)
            ft.move_to("2026-12-04 10:01:05")
            self.assertEqual(self.post_events([make_event()]).status_code, 202)

    @freeze_time("2026-12-04 10:00:30")
    def test_other_terminal_not_affected(self):
        Terminal.objects.create(
            serial="GS2", name="Second", direction="in", secret="other-secret"
        )
        for _ in range(3):
            self.post_events([make_event()])
        self.assertEqual(self.post_events([make_event()]).status_code, 429)
        r = self.post_events([make_event()], serial="GS2", secret="other-secret")
        self.assertEqual(r.status_code, 202)

    @freeze_time("2026-12-04 10:00:30")
    def test_failed_auth_does_not_count(self):
        for _ in range(5):
            r = self.post_events([make_event()], secret="wrong")
            self.assertEqual(r.status_code, 401)
        for _ in range(3):
            self.assertEqual(self.post_events([make_event()]).status_code, 202)

    def test_redis_down_allows_requests(self):
        down = redis.exceptions.ConnectionError("redis yo'q")
        with patch("access.ratelimit.get_redis", side_effect=down):
            for _ in range(5):
                self.assertEqual(self.post_events([make_event()]).status_code, 202)