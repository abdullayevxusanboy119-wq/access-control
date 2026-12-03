import hashlib
import hmac
import json
import time
import uuid
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from .models import AccessGrant, Department, Employee, PassEvent, Terminal

URL = "/api/terminal/events"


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
        dep = Department.objects.create(name="IT")
        self.emp = Employee.objects.create(
            employee_no="1001", full_name="Ali", department=dep
        )
        self.term = Terminal.objects.create(
            serial="GS1", name="Main", direction="in", secret="top-secret"
        )
        AccessGrant.objects.create(employee=self.emp, terminal=self.term)

    def post_events(self, events=None, *, serial="GS1", secret="top-secret",
                    ts=None, signature=None, body=None, headers=True):
        if body is None:
            body = json.dumps({"events": events}).encode()
        ts = int(time.time()) if ts is None else ts
        if signature is None:
            signature = sign(secret, ts, body)
        extra = {}
        if headers:
            extra = {
                "HTTP_X_TERMINAL_SERIAL": serial,
                "HTTP_X_TIMESTAMP": str(ts),
                "HTTP_X_SIGNATURE": signature,
            }
        return self.client.post(
            URL, data=body, content_type="application/json", **extra
        )


class SignatureTests(ApiBase):
    def test_valid_signature(self):
        e = make_event()
        r = self.post_events([e])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(
            r.json()["results"],
            [{"event_id": e["event_id"], "status": "saved", "result": "allowed"}],
        )
        self.assertEqual(PassEvent.objects.count(), 1)

    def test_unknown_terminal_401(self):
        r = self.post_events([make_event()], serial="NOPE")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(PassEvent.objects.count(), 0)

    def test_wrong_secret_401(self):
        r = self.post_events([make_event()], secret="other")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(PassEvent.objects.count(), 0)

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
        self.assertEqual(r.status_code, 200)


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

    def test_100_events_ok(self):
        r = self.post_events([make_event() for _ in range(100)])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["results"]), 100)

    def test_duplicate_via_api(self):
        e = make_event()
        first = self.post_events([e]).json()["results"][0]
        second = self.post_events([e]).json()["results"][0]
        self.assertEqual(first["status"], "saved")
        self.assertEqual(second["status"], "duplicate")
        self.assertEqual(second["result"], first["result"])
        self.assertEqual(PassEvent.objects.count(), 1)