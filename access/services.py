import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import Employee, PassEvent, Terminal
from .rules import PassContext, evaluate

MAX_FUTURE = timedelta(minutes=5)
MAX_AGE = timedelta(days=30)


class EventRejected(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


@dataclass
class ParsedEvent:
    event_id: uuid.UUID
    employee_no: str
    occurred_at: datetime
    direction: str


def parse_event(terminal, raw):
    """Xom hodisani tekshiradi. Yaroqsiz bo'lsa EventRejected ko'taradi."""
    if not isinstance(raw, dict):
        raise EventRejected("invalid_event")

    try:
        event_id = uuid.UUID(str(raw.get("event_id")))
    except ValueError:
        raise EventRejected("invalid_event_id")

    employee_no = str(raw.get("employee_no") or "").strip()
    if not employee_no:
        raise EventRejected("employee_no_required")

    try:
        occurred_at = parse_datetime(str(raw.get("occurred_at")))
    except ValueError:
        occurred_at = None
    if occurred_at is None:
        raise EventRejected("invalid_occurred_at")
    if timezone.is_naive(occurred_at):
        raise EventRejected("occurred_at_no_timezone")

    if terminal.direction == Terminal.Direction.BOTH:
        direction = raw.get("direction")
        if direction is None:
            raise EventRejected("direction_required")
        if direction not in ("in", "out"):
            raise EventRejected("invalid_direction")
    else:
        direction = terminal.direction

    return ParsedEvent(event_id, employee_no, occurred_at, direction)


def _time_error(occurred_at, now):
    if occurred_at > now + MAX_FUTURE:
        return "occurred_at_in_future"
    if occurred_at < now - MAX_AGE:
        return "occurred_at_too_old"
    return None


def _result_dict(obj, status):
    data = {"event_id": str(obj.event_id), "status": status, "result": obj.result}
    if obj.result == PassEvent.Result.DENIED:
        data["deny_reason"] = obj.deny_reason
    return data


def process_event(terminal, ev, now):
    with transaction.atomic():
        # Xodim qatorini qulflaymiz: bir xodimning hodisalari ketma-ket
        # qayta ishlanadi (repeat_pass bir nechta worker bilan ham to'g'ri).
        employee = (
            Employee.objects.select_for_update()
            .filter(employee_no=ev.employee_no)
            .first()
        )

        existing = PassEvent.objects.filter(
            terminal=terminal, event_id=ev.event_id
        ).first()
        if existing:
            return _result_dict(existing, "duplicate")

        error = _time_error(ev.occurred_at, now)
        if error:
            return {"event_id": str(ev.event_id), "status": "rejected", "error": error}

        reason = evaluate(
            PassContext(
                terminal=terminal,
                employee=employee,
                occurred_at=ev.occurred_at,
                direction=ev.direction,
            )
        )

        try:
            with transaction.atomic():  # savepoint
                obj = PassEvent.objects.create(
                    terminal=terminal,
                    employee=employee,
                    employee_no=ev.employee_no,
                    event_id=ev.event_id,
                    occurred_at=ev.occurred_at,
                    received_at=now,
                    direction=ev.direction,
                    result=(
                        PassEvent.Result.DENIED if reason else PassEvent.Result.ALLOWED
                    ),
                    deny_reason=reason or "",
                )
        except IntegrityError:
            # Parallel so'rov xuddi shu hodisani biz bilan bir vaqtda saqlab qo'ydi.
            existing = PassEvent.objects.get(terminal=terminal, event_id=ev.event_id)
            return _result_dict(existing, "duplicate")

        return _result_dict(obj, "saved")


def process_batch(terminal, raw_events, now=None):
    """Paketni occurred_at bo'yicha tartiblab qayta ishlaydi.

    Natijalar kirish tartibida qaytadi. Bitta hodisa xato bo'lsa,
    qolganlari baribir qayta ishlanadi.
    """
    now = now or timezone.now()
    results = [None] * len(raw_events)
    parsed = []

    for i, raw in enumerate(raw_events):
        try:
            parsed.append((i, parse_event(terminal, raw)))
        except EventRejected as e:
            event_id = raw.get("event_id") if isinstance(raw, dict) else None
            results[i] = {"event_id": event_id, "status": "rejected", "error": e.code}

    parsed.sort(key=lambda pair: pair[1].occurred_at)

    for i, ev in parsed:
        results[i] = process_event(terminal, ev, now)

    return results