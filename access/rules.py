from dataclasses import dataclass
from datetime import timedelta
from functools import cached_property
from zoneinfo import ZoneInfo

from .models import AccessGrant, PassEvent

TASHKENT = ZoneInfo("Asia/Tashkent")
REPEAT_WINDOW = timedelta(seconds=60)


@dataclass
class PassContext:
    """Bitta o'tishni tekshirish uchun kerakli hamma narsa."""

    terminal: object
    employee: object  # Employee yoki None
    occurred_at: object  # tz-aware datetime
    direction: str  # "in" yoki "out"

    @cached_property
    def grants(self):
        return list(
            AccessGrant.objects.filter(employee=self.employee, terminal=self.terminal)
        )


# Har bir qoida funksiyasi qoida BUZILGAN bo'lsa True qaytaradi.

def employee_not_found(ctx):
    return ctx.employee is None


def employee_inactive(ctx):
    return not ctx.employee.is_active


def no_access(ctx):
    return not ctx.grants


def _grant_matches(grant, local):
    if grant.weekdays and local.isoweekday() not in grant.weekdays:
        return False
    t = local.time()
    start, end = grant.time_from, grant.time_to
    if start is not None and end is not None and start > end:
        # tungi oyna, masalan 22:00-06:00
        return t >= start or t <= end
    if start is not None and t < start:
        return False
    if end is not None and t > end:
        return False
    return True


def outside_schedule(ctx):
    local = ctx.occurred_at.astimezone(TASHKENT)
    return not any(_grant_matches(g, local) for g in ctx.grants)


def repeat_pass(ctx):
    return PassEvent.objects.filter(
        employee=ctx.employee,
        terminal=ctx.terminal,
        direction=ctx.direction,
        result=PassEvent.Result.ALLOWED,
        cancelled_at__isnull=True,
        occurred_at__gte=ctx.occurred_at - REPEAT_WINDOW,
        occurred_at__lte=ctx.occurred_at,
    ).exists()


# TARTIB MUHIM: birinchi buzilgan qoida deny_reason bo'ladi.
RULES = [
    ("employee_not_found", employee_not_found),
    ("employee_inactive", employee_inactive),
    ("no_access", no_access),
    ("outside_schedule", outside_schedule),
    ("repeat_pass", repeat_pass),
]


def evaluate(ctx):
    """None (ruxsat bor) yoki birinchi buzilgan qoidaning nomini qaytaradi."""
    for reason, violated in RULES:
        if violated(ctx):
            return reason
    return None