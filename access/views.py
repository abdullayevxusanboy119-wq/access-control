import json
from datetime import date

from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from kombu.exceptions import OperationalError
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .attendance import daily_report, monthly_report
from .auth import TerminalSignatureAuthentication
from .models import Batch, PassEvent
from .ratelimit import TerminalRateThrottle
from .tasks import process_batch_task

MAX_BATCH = 100


# ---------- Faqat hujjat (Swagger) uchun: sxema shakllari ----------

EventsRequestDoc = inline_serializer(
    "EventsRequest",
    fields={"events": serializers.ListField(child=serializers.DictField())},
)

BatchAcceptedDoc = inline_serializer(
    "BatchAccepted",
    fields={
        "batch_id": serializers.UUIDField(),
        "status": serializers.CharField(),
    },
)

BatchDetailDoc = inline_serializer(
    "BatchDetail",
    fields={
        "batch_id": serializers.UUIDField(),
        "status": serializers.CharField(),
        "created_at": serializers.DateTimeField(),
        "finished_at": serializers.DateTimeField(allow_null=True),
        "results": serializers.ListField(child=serializers.DictField()),
        "error": serializers.CharField(required=False),
    },
)

DailyDoc = inline_serializer(
    "DailyAttendance",
    fields={
        "date": serializers.DateField(),
        "results": serializers.ListField(child=serializers.DictField()),
    },
)

MonthlyDoc = inline_serializer(
    "MonthlyAttendance",
    fields={
        "month": serializers.CharField(),
        "results": serializers.ListField(child=serializers.DictField()),
    },
)

CancelRequestDoc = inline_serializer(
    "CancelRequest",
    fields={"reason": serializers.CharField()},
)

CancelResponseDoc = inline_serializer(
    "CancelResponse",
    fields={
        "id": serializers.IntegerField(),
        "cancelled": serializers.BooleanField(),
        "already": serializers.BooleanField(),
    },
)

DEPARTMENT_PARAM = OpenApiParameter(
    "department", int, OpenApiParameter.QUERY, required=False
)


class TerminalEventsView(APIView):
    # Terminal JWT ishlatmaydi: HMAC imzosi bilan kiradi.
    authentication_classes = [TerminalSignatureAuthentication]
    permission_classes = []
    throttle_classes = [TerminalRateThrottle]

    @extend_schema(request=EventsRequestDoc, responses={202: BatchAcceptedDoc})
    def post(self, request):
        try:
            payload = json.loads(request.body)
        except ValueError:
            return Response({"error": "invalid_json"}, status=400)

        events = payload.get("events") if isinstance(payload, dict) else None
        if not isinstance(events, list) or not 1 <= len(events) <= MAX_BATCH:
            return Response({"error": "events_must_be_1_to_100"}, status=400)

        # Avval bazaga saqlaymiz, keyin navbatga faqat id yuboramiz.
        batch = Batch.objects.create(terminal=request.user, payload=events)
        try:
            process_batch_task.delay(str(batch.id))
        except OperationalError:
            # Navbat (Redis) ishlamayapti: yetim paket qolmasin, terminal qayta yuboradi.
            batch.delete()
            return Response({"error": "queue_unavailable"}, status=503)

        return Response({"batch_id": str(batch.id), "status": "queued"}, status=202)


class TerminalBatchView(APIView):
    authentication_classes = [TerminalSignatureAuthentication]
    permission_classes = []
    throttle_classes = [TerminalRateThrottle]

    @extend_schema(responses={200: BatchDetailDoc})
    def get(self, request, batch_id):
        # Faqat o'z paketini ko'radi. Begona paket uchun ham 404 (borligini oshkor qilmaymiz).
        batch = Batch.objects.filter(pk=batch_id, terminal=request.user).first()
        if batch is None:
            return Response({"error": "batch_not_found"}, status=404)

        data = {
            "batch_id": str(batch.id),
            "status": batch.status,
            "created_at": batch.created_at,
            "finished_at": batch.finished_at,
            "results": batch.results,
        }
        if batch.status == Batch.Status.FAILED:
            data["error"] = "processing_failed"  # ichki xato matnini tashqariga bermaymiz
        return Response(data)


def _department(request):
    raw = request.query_params.get("department")
    return int(raw) if raw not in (None, "") else None


class DailyAttendanceView(APIView):
    @extend_schema(
        parameters=[
            OpenApiParameter("date", str, OpenApiParameter.QUERY, required=True),
            DEPARTMENT_PARAM,
        ],
        responses={200: DailyDoc},
    )
    def get(self, request):
        try:
            day = date.fromisoformat(request.query_params.get("date", ""))
        except ValueError:
            return Response({"error": "invalid_date"}, status=400)
        try:
            department = _department(request)
        except ValueError:
            return Response({"error": "invalid_department"}, status=400)
        return Response(
            {"date": day.isoformat(), "results": daily_report(day, department)}
        )


class MonthlyAttendanceView(APIView):
    @extend_schema(
        parameters=[
            OpenApiParameter("month", str, OpenApiParameter.QUERY, required=True),
            DEPARTMENT_PARAM,
        ],
        responses={200: MonthlyDoc},
    )
    def get(self, request):
        try:
            year, month = map(int, request.query_params.get("month", "").split("-"))
            date(year, month, 1)
        except ValueError:
            return Response({"error": "invalid_month"}, status=400)
        try:
            department = _department(request)
        except ValueError:
            return Response({"error": "invalid_department"}, status=400)
        return Response(
            {
                "month": f"{year:04d}-{month:02d}",
                "results": monthly_report(year, month, department),
            }
        )


class CancelEventView(APIView):
    @extend_schema(request=CancelRequestDoc, responses={200: CancelResponseDoc})
    def post(self, request, event_id):
        data = request.data
        reason = data.get("reason") if hasattr(data, "get") else None
        if not isinstance(reason, str) or not reason.strip():
            return Response({"error": "reason_required"}, status=400)

        # Atomik: shart (cancelled_at IS NULL) va yozish bitta UPDATE ichida.
        # Parallel ikkita so'rovdan faqat bittasi rowcount=1 oladi.
        updated = PassEvent.objects.filter(
            pk=event_id, cancelled_at__isnull=True
        ).update(
            cancelled_at=timezone.now(),
            cancelled_by=request.user,
            cancel_reason=reason.strip(),
        )

        if updated:
            return Response({"id": event_id, "cancelled": True, "already": False})

        if not PassEvent.objects.filter(pk=event_id).exists():
            return Response({"error": "event_not_found"}, status=404)

        return Response({"id": event_id, "cancelled": True, "already": True})