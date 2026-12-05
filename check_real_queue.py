import hashlib
import hmac
import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from rest_framework.test import APIClient  # noqa: E402

from access.models import Terminal  # noqa: E402

SERIAL = "SEED-01"  # faqat "kirish" terminali: direction yuborish shart emas
HOST = "localhost"

terminal = Terminal.objects.get(serial=SERIAL)
client = APIClient()


def signed_headers(body):
    # Imzo: HMAC-SHA256(secret, timestamp + "." + xom tana)
    ts = str(int(time.time()))
    sig = hmac.new(
        terminal.secret.encode(), ts.encode() + b"." + body, hashlib.sha256
    ).hexdigest()
    return {
        "HTTP_X_TERMINAL_SERIAL": SERIAL,
        "HTTP_X_TIMESTAMP": ts,
        "HTTP_X_SIGNATURE": sig,
        "SERVER_NAME": HOST,
    }


event_time = datetime.now(timezone.utc) - timedelta(minutes=1)
payload = {
    "events": [
        {
            "event_id": str(uuid.uuid4()),
            "employee_no": "SEED0001",
            "occurred_at": event_time.isoformat(),
        }
    ]
}
body = json.dumps(payload).encode()

# 1) POST: paket navbatga tushishi kerak
resp = client.generic(
    "POST", "/api/terminal/events", body,
    content_type="application/json", **signed_headers(body),
)
print("POST status:", resp.status_code, resp.json())
if resp.status_code != 202:
    raise SystemExit("202 kutilgan edi, to'xtadik")

batch_id = resp.json()["batch_id"]

# 2) GET: worker ishlab bo'lguncha 20 soniya kutamiz
for attempt in range(20):
    got = client.generic(
        "GET", f"/api/terminal/batches/{batch_id}", b"", **signed_headers(b"")
    )
    status = got.json().get("status")
    print(f"{attempt + 1}-urinish: status={status}")
    if status in ("done", "failed"):
        print("Yakuniy javob:", json.dumps(got.json(), ensure_ascii=False, indent=2))
        break
    time.sleep(1)
else:
    print("20 soniyada tugamadi: worker ishlamayotgan bo'lishi mumkin")