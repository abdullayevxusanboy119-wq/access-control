import json

from rest_framework.response import Response
from rest_framework.views import APIView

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