import datetime
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class Department(models.Model):
    name = models.CharField(max_length=200)
    work_start = models.TimeField(default=datetime.time(9, 0))

    def __str__(self):
        return self.name


class Employee(models.Model):
    employee_no = models.CharField(max_length=50, unique=True)
    full_name = models.CharField(max_length=200)
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, related_name="employees"
    )
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.employee_no} {self.full_name}"


class Terminal(models.Model):
    class Direction(models.TextChoices):
        IN = "in", "In"
        OUT = "out", "Out"
        BOTH = "both", "Both"

    serial = models.CharField(max_length=64, unique=True)
    name = models.CharField(max_length=200)
    direction = models.CharField(max_length=4, choices=Direction.choices)
    secret = models.CharField(max_length=128)

    def __str__(self):
        return f"{self.serial} {self.name}"


class AccessGrant(models.Model):
    """Xodimga terminal bo'yicha ruxsat.

    weekdays: ISO raqamlar ro'yxati (1=dushanba ... 7=yakshanba).
    Bo'sh (None yoki []) bo'lsa kunlar bo'yicha cheklov yo'q.
    time_from / time_to: Toshkent vaqti. Bo'sh bo'lsa soatlar bo'yicha cheklov yo'q.
    """

    employee = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name="grants"
    )
    terminal = models.ForeignKey(
        Terminal, on_delete=models.CASCADE, related_name="grants"
    )
    weekdays = models.JSONField(null=True, blank=True)
    time_from = models.TimeField(null=True, blank=True)
    time_to = models.TimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["employee", "terminal"], name="ix_grant_emp_term")]


class PassEvent(models.Model):
    class Direction(models.TextChoices):
        IN = "in", "In"
        OUT = "out", "Out"

    class Result(models.TextChoices):
        ALLOWED = "allowed", "Allowed"
        DENIED = "denied", "Denied"

    terminal = models.ForeignKey(
        Terminal, on_delete=models.PROTECT, related_name="events"
    )
    employee = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="events",
    )
    # Terminal yuborgan xom qiymat. Xodim topilmasa ham nima kelgani saqlanadi.
    employee_no = models.CharField(max_length=50)
    event_id = models.UUIDField()
    occurred_at = models.DateTimeField()
    received_at = models.DateTimeField(default=timezone.now)
    direction = models.CharField(max_length=3, choices=Direction.choices)
    result = models.CharField(max_length=7, choices=Result.choices)
    deny_reason = models.CharField(max_length=32, blank=True, default="")

    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    cancel_reason = models.TextField(blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["terminal", "event_id"], name="uniq_terminal_event_id"
            )
        ]
        indexes = [
            models.Index(fields=["employee", "occurred_at"], name="ix_event_emp_time"),
            models.Index(
                fields=["employee", "terminal", "direction", "occurred_at"],
                name="ix_event_repeat",
            ),
            models.Index(fields=["occurred_at"], name="ix_event_time"),
        ]


class Batch(models.Model):
    """Terminal yuborgan paket. Navbatga faqat id ketadi, hodisalar shu yerda turadi."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        PROCESSING = "processing", "Processing"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    # UUID: tartib raqami emas, shuning uchun uni taxmin qilib bo'lmaydi.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    terminal = models.ForeignKey(
        Terminal, on_delete=models.PROTECT, related_name="batches"
    )
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.QUEUED
    )
    payload = models.JSONField()  # terminal yuborgan xom hodisalar ro'yxati
    results = models.JSONField(null=True, blank=True)  # tayyor bo'lgach to'ladi
    error = models.CharField(max_length=200, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)