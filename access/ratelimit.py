import time

import redis
from django.conf import settings
from rest_framework.throttling import BaseThrottle

_client = None


def get_redis():
    """Bitta umumiy Redis ulanishi (REDIS_URL dan). Testlarda soxta bilan almashtiriladi."""
    global _client
    if _client is None:
        # Timeout: Redis o'lik bo'lsa, so'rov osilib qolmasin.
        _client = redis.Redis.from_url(
            settings.REDIS_URL, socket_connect_timeout=1, socket_timeout=1
        )
    return _client


def hit(terminal_id):
    """Terminalning joriy daqiqadagi so'rovlar sonini 1 ga oshiradi va qaytaradi."""
    window = int(time.time() // 60)  # har daqiqa yangi kalit
    key = f"rl:{terminal_id}:{window}"
    pipe = get_redis().pipeline()  # MULTI/EXEC: ikkala buyruq birga bajariladi
    pipe.incr(key)
    pipe.expire(key, 120)  # eski kalitlar o'zi o'chadi
    count, _ = pipe.execute()
    return count


class TerminalRateThrottle(BaseThrottle):
    """Terminal uchun daqiqada RATE_LIMIT_PER_MINUTE ta so'rov. Oshsa 429."""

    def allow_request(self, request, view):
        # Autentifikatsiyadan KEYIN ishlaydi: request.user = terminal.
        try:
            count = hit(request.user.pk)
        except redis.RedisError:
            return True  # Redis ishlamasa terminalni to'smaymiz (fail-open)
        return count <= settings.RATE_LIMIT_PER_MINUTE

    def wait(self):
        # Retry-After sarlavhasi: daqiqa tugashigacha qolgan soniyalar.
        return 60 - int(time.time()) % 60