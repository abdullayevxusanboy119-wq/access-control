import secrets
from datetime import datetime, time

from django.db.models import ProtectedError
from django.utils.dateparse import parse_datetime
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.generics import ListAPIView
from rest_framework.pagination import CursorPagination, PageNumberPagination
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet

from .models import AccessGrant, Department, Employee, PassEvent, Terminal
from .rules import TASHKENT
from .serializers import (
    AccessGrantSerializer,
    DepartmentSerializer,
    EmployeeSerializer,
    PassEventSerializer,
    TerminalSerializer,
)


# ---------- So'rov parametrlarini tekshirish ----------

def int_param(request, name):
    raw = request.query_params.get(name)
    if raw in (None, ""):
        return None
    try:
        return int(raw)
    except ValueError:
        raise ValidationError({name: "must_be_integer"})


def bool_param(request, name):
    raw = request.query_params.get(name)
    if raw in (None, ""):
        return None
    if raw.lower() in ("true", "1"):
        return True
    if raw.lower() in ("false", "0"):
        return False
    raise ValidationError({name: "must_be_true_or_false"})


def choice_param(request, name, allowed):
    raw = request.query_params.get(name)
    if raw in (None, ""):
        return None
    if raw not in allowed:
        raise ValidationError({name: "invalid_choice"})
    return raw


def datetime_param(request, name):
    """ISO vaqt yoki sana. Vaqt zonasiz bo'lsa Toshkent vaqti deb olinadi."""
    raw = request.query_params.get(name)
    if raw in (None, ""):
        return None
    try:
        value = parse_datetime(raw)
    except ValueError:
        value = None
    if value is None:
        try:
            value = datetime.combine(datetime.fromisoformat(raw).date(), time.min)
        except ValueError:
            raise ValidationError({name: "invalid_datetime"})
    if value.tzinfo is None:
        value = value.replace(tzinfo=TASHKENT)
    return value


# ---------- Umumiy qismlar ----------

class AdminPagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 200


class ProtectedDeleteMixin:
    """Bog'liq yozuvlari (hodisalar) bor obyektni o'chirishda 500 emas, 409 qaytaradi."""

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response({"error": "has_related_records"}, status=409)


# ---------- CRUD ----------

class DepartmentViewSet(ProtectedDeleteMixin, ModelViewSet):
    queryset = Department.objects.order_by("id")
    serializer_class = DepartmentSerializer
    pagination_class = AdminPagination


class EmployeeViewSet(ProtectedDeleteMixin, ModelViewSet):
    queryset = Employee.objects.order_by("id")
    serializer_class = EmployeeSerializer
    pagination_class = AdminPagination

    def get_queryset(self):
        qs = super().get_queryset()
        request = self.request
        department = int_param(request, "department")
        if department is not None:
            qs = qs.filter(department_id=department)
        is_active = bool_param(request, "is_active")
        if is_active is not None:
            qs = qs.filter(is_active=is_active)
        employee_no = request.query_params.get("employee_no")
        if employee_no:
            qs = qs.filter(employee_no=employee_no)
        return qs


class TerminalViewSet(ProtectedDeleteMixin, ModelViewSet):
    queryset = Terminal.objects.order_by("id")
    serializer_class = TerminalSerializer
    pagination_class = AdminPagination

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        secret = secrets.token_hex(32)
        serializer.save(secret=secret)
        # Kalit faqat shu javobda ko'rsatiladi.
        return Response({**serializer.data, "secret": secret}, status=201)

    @action(detail=True, methods=["post"], url_path="rotate-secret")
    def rotate_secret(self, request, pk=None):
        terminal = self.get_object()
        terminal.secret = secrets.token_hex(32)
        terminal.save(update_fields=["secret"])
        # Yangi kalit faqat shu javobda ko'rsatiladi, eskisi darhol ishlamay qoladi.
        return Response({"id": terminal.pk, "serial": terminal.serial, "secret": terminal.secret})


class AccessGrantViewSet(ModelViewSet):
    queryset = AccessGrant.objects.order_by("id")
    serializer_class = AccessGrantSerializer
    pagination_class = AdminPagination

    def get_queryset(self):
        qs = super().get_queryset()
        employee = int_param(self.request, "employee")
        if employee is not None:
            qs = qs.filter(employee_id=employee)
        terminal = int_param(self.request, "terminal")
        if terminal is not None:
            qs = qs.filter(terminal_id=terminal)
        return qs


# ---------- Hodisalar ro'yxati ----------

class EventCursorPagination(CursorPagination):
    page_size = 50
    page_size_query_param = "limit"
    max_page_size = 200
    # occurred_at bo'yicha indeks bor (ix_event_time); id tenglikda tartibni barqaror qiladi.
    ordering = ("-occurred_at", "-id")


class EventListView(ListAPIView):
    serializer_class = PassEventSerializer
    pagination_class = EventCursorPagination

    def get_queryset(self):
        request = self.request
        qs = PassEvent.objects.select_related("terminal")

        employee = int_param(request, "employee")
        if employee is not None:
            qs = qs.filter(employee_id=employee)

        employee_no = request.query_params.get("employee_no")
        if employee_no:
            qs = qs.filter(employee_no=employee_no)

        terminal = int_param(request, "terminal")
        if terminal is not None:
            qs = qs.filter(terminal_id=terminal)

        direction = choice_param(request, "direction", PassEvent.Direction.values)
        if direction:
            qs = qs.filter(direction=direction)

        result = choice_param(request, "result", PassEvent.Result.values)
        if result:
            qs = qs.filter(result=result)

        deny_reason = request.query_params.get("deny_reason")
        if deny_reason:
            qs = qs.filter(deny_reason=deny_reason)

        cancelled = bool_param(request, "cancelled")
        if cancelled is not None:
            qs = qs.filter(cancelled_at__isnull=not cancelled)

        occurred_from = datetime_param(request, "occurred_from")
        if occurred_from is not None:
            qs = qs.filter(occurred_at__gte=occurred_from)

        occurred_to = datetime_param(request, "occurred_to")
        if occurred_to is not None:
            qs = qs.filter(occurred_at__lt=occurred_to)

        return qs