import json
from datetime import date

from rest_framework.response import Response
from rest_framework.views import APIView

from .attendance import daily_report, monthly_report
from .auth import TerminalSignatureAuthentication
from .services import process_batch

MAX_BATCH = 100


class TerminalEventsView(APIView):
    authentication_classes = [TerminalSignatureAuthentication]
    permission_classes = []

    def post(self, request):
        try:
            payload = json.loads(request.body)
        except ValueError:
            return Response({"error": "invalid_json"}, status=400)

        events = payload.get("events") if isinstance(payload, dict) else None
        if not isinstance(events, list) or not 1 <= len(events) <= MAX_BATCH:
            return Response({"error": "events_must_be_1_to_100"}, status=400)

        results = process_batch(request.user, events)  # request.user = terminal
        return Response({"results": results})


def _department(request):
    raw = request.query_params.get("department")
    return int(raw) if raw not in (None, "") else None


class DailyAttendanceView(APIView):
    permission_classes = []  # JWT keyingi qadamda qo'shiladi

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
    permission_classes = []  # JWT keyingi qadamda qo'shiladi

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