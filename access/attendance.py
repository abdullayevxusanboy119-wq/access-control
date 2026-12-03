from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.utils import timezone

from .models import Employee, PassEvent
from .rules import TASHKENT

MAX_OPEN = timedelta(hours=16)
LOOKBACK = timedelta(days=1)  # kunlik hisobot uchun oldingi kundan boshlab o'qiymiz


@dataclass
class Session:
    in_at: datetime
    out_at: datetime | None
    state: str  # "paired" | "missing" | "inside"


# ---------- Toza mantiq (DB yo'q) ----------

def build_sessions(events, now):
    """events: [(occurred_at, "in"/"out"), ...], faqat allowed va bekor qilinmaganlar.

    4.1-bo'limdagi juftlash qoidasi. "16 soatdan eski" = qat'iy > 16 soat.
    """
    sessions = []
    open_in = None
    for at, direction in sorted(events, key=lambda e: e[0]):
        if direction == "in":
            if open_in is None:
                open_in = at
            elif at - open_in > MAX_OPEN:
                sessions.append(Session(open_in, None, "missing"))
                open_in = at
            # aks holda yangi kirish e'tiborsiz qoldiriladi
        else:
            if open_in is None:
                continue  # ochiq kirishsiz chiqish e'tiborsiz
            if at - open_in <= MAX_OPEN:
                sessions.append(Session(open_in, at, "paired"))
            else:
                sessions.append(Session(open_in, None, "missing"))
                # chiqish e'tiborsiz qoldiriladi
            open_in = None

    if open_in is not None:
        state = "missing" if now - open_in > MAX_OPEN else "inside"
        sessions.append(Session(open_in, None, state))
    return sessions


def local_date(value):
    return value.astimezone(TASHKENT).date()


def summarize_day(sessions, work_start):
    """sessions: faqat shu kunga tegishli (kirishi shu kunda bo'lgan) seanslar."""
    if not sessions:
        return {
            "first_in": None,
            "last_out": None,
            "worked_minutes": 0,
            "status": "absent",
            "is_late": False,
        }
    paired = [s for s in sessions if s.state == "paired"]
    seconds = sum((s.out_at - s.in_at).total_seconds() for s in paired)
    if any(s.state == "missing" for s in sessions):
        status = "missing_out"
    elif any(s.state == "inside" for s in sessions):
        status = "inside"
    else:
        status = "present"
    first_in = sessions[0].in_at
    return {
        "first_in": first_in,
        "last_out": paired[-1].out_at if paired else None,
        "worked_minutes": int(seconds // 60),
        "status": status,
        "is_late": first_in.astimezone(TASHKENT).time() > work_start,
    }


def day_summary(events, day, work_start, now):
    sessions = build_sessions(events, now)
    mine = [s for s in sessions if local_date(s.in_at) == day]
    return summarize_day(mine, work_start)


# ---------- DB qatlami: so'rovlar soni xodimlar soniga bog'liq emas ----------

def _midnight(d):
    return datetime.combine(d, time.min, tzinfo=TASHKENT)


def _iso(value):
    return value.astimezone(TASHKENT).isoformat() if value else None


def _employees(department_id):
    qs = (
        Employee.objects.filter(is_active=True)
        .select_related("department")
        .order_by("employee_no")
    )
    if department_id is not None:
        qs = qs.filter(department_id=department_id)
    return list(qs)  # 1-so'rov


def _events_by_employee(department_id, start, end):
    qs = PassEvent.objects.filter(
        result=PassEvent.Result.ALLOWED,
        cancelled_at__isnull=True,
        employee__is_active=True,
        occurred_at__gte=start,
        occurred_at__lt=end,
    )
    if department_id is not None:
        qs = qs.filter(employee__department_id=department_id)
    grouped = defaultdict(list)
    rows = qs.order_by("employee_id", "occurred_at", "id").values_list(
        "employee_id", "occurred_at", "direction"
    )  # 2-so'rov: model obyektlarisiz
    for employee_id, at, direction in rows:
        grouped[employee_id].append((at, direction))
    return grouped


def daily_report(day, department_id=None, now=None):
    now = now or timezone.now()
    start = _midnight(day) - LOOKBACK
    end = _midnight(day) + timedelta(days=2)  # kirish 23:59 bo'lsa, chiqish ertasi kunga tushadi
    employees = _employees(department_id)
    events = _events_by_employee(department_id, start, end)

    rows = []
    for emp in employees:
        sessions = build_sessions(events.get(emp.id, []), now)
        mine = [s for s in sessions if local_date(s.in_at) == day]
        s = summarize_day(mine, emp.department.work_start)
        rows.append(
            {
                "employee_id": emp.id,
                "employee_no": emp.employee_no,
                "full_name": emp.full_name,
                "department_id": emp.department_id,
                "first_in": _iso(s["first_in"]),
                "last_out": _iso(s["last_out"]),
                "worked_minutes": s["worked_minutes"],
                "status": s["status"],
                "is_late": s["is_late"],
            }
        )
    return rows


def monthly_report(year, month, department_id=None, now=None):
    now = now or timezone.now()
    first = date(year, month, 1)
    next_first = date(year + (month == 12), month % 12 + 1, 1)
    start = _midnight(first) - LOOKBACK
    end = _midnight(next_first) + timedelta(days=1)
    employees = _employees(department_id)
    events = _events_by_employee(department_id, start, end)

    rows = []
    for emp in employees:
        by_day = defaultdict(list)
        for s in build_sessions(events.get(emp.id, []), now):
            d = local_date(s.in_at)
            if first <= d < next_first:
                by_day[d].append(s)

        worked = present = late = missing = 0
        for sessions in by_day.values():
            s = summarize_day(sessions, emp.department.work_start)
            worked += s["worked_minutes"]
            present += 1
            late += s["is_late"]
            missing += s["status"] == "missing_out"
        rows.append(
            {
                "employee_id": emp.id,
                "employee_no": emp.employee_no,
                "full_name": emp.full_name,
                "department_id": emp.department_id,
                "worked_minutes": worked,
                "days_present": present,
                "days_late": late,
                "days_missing_out": missing,
            }
        )
    return rows