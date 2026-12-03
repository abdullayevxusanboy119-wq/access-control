import hashlib
import hmac
import time

from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import Terminal

MAX_SKEW_SECONDS = 300  # 5 daqiqa


class TerminalSignatureAuthentication(BaseAuthentication):
    """X-Terminal-Serial / X-Timestamp / X-Signature bo'yicha terminalni aniqlaydi.

    X-Signature = hex(HMAC-SHA256(secret, X-Timestamp + "." + xom tana baytlari)).
    Har qanday xatoda bir xil umumiy xabar qaytadi (sababni oshkor qilmaymiz).
    """

    def authenticate_header(self, request):
        return "Signature"  # shu tufayli xato 403 emas, 401 bo'ladi

    def authenticate(self, request):
        serial = request.headers.get("X-Terminal-Serial")
        timestamp = request.headers.get("X-Timestamp")
        signature = request.headers.get("X-Signature")
        if not (serial and timestamp and signature):
            raise AuthenticationFailed("invalid_credentials")

        terminal = Terminal.objects.filter(serial=serial).first()
        if terminal is None:
            raise AuthenticationFailed("invalid_credentials")

        try:
            ts = int(timestamp)
        except ValueError:
            raise AuthenticationFailed("invalid_credentials")
        if abs(time.time() - ts) > MAX_SKEW_SECONDS:
            raise AuthenticationFailed("invalid_credentials")

        expected = hmac.new(
            terminal.secret.encode(),
            timestamp.encode() + b"." + request.body,
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected.encode(), signature.lower().encode()):
            raise AuthenticationFailed("invalid_credentials")

        return (terminal, None)