from datetime import date, timedelta
from statistics import mean
from time import perf_counter

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIRequestFactory, force_authenticate

from access.models import Employee, PassEvent
from access.rules import TASHKENT
from access.views import DailyAttendanceView, MonthlyAttendanceView

DAILY_LIMIT_MS = 300
MONTHLY_LIMIT_MS = 2000


def default_day():
    """Eng oxirgi ish kuni (shanba-yakshanba emas), bugundan oldin."""
    day = timezone.now().astimezone(TASHKENT).date() - timedelta(days=1)
    while day.isoweekday() > 5:
        day -= timedelta(days=1)
    return day


def default_month():
    """Seed 30 kunlik, shuning uchun bugundan 15 kun oldingi oyni olamiz."""
    d = timezone.now().astimezone(TASHKENT).date() - timedelta(days=15)
    return f"{d.year:04d}-{d.month:02d}"


class Command(BaseCommand):
    help = "Kunlik va oylik hisobot endpointlarining tezligini o'lchaydi."

    def add_arguments(self, parser):
        parser.add_argument("--runs", type=int, default=10, help="Har endpoint necha marta chaqiriladi.")
        parser.add_argument("--date", type=date.fromisoformat, default=None, help="Kunlik hisobot sanasi, YYYY-MM-DD.")
        parser.add_argument("--month", default=None, help="Oylik hisobot oyi, YYYY-MM.")

    def handle(self, *args, **options):
        employees = Employee.objects.filter(is_active=True).count()
        events = PassEvent.objects.count()
        if not employees or not events:
            raise CommandError("Ma'lumot yo'q. Avval: python manage.py seed")

        day = options["date"] or default_day()
        month = options["month"] or default_month()
        runs = options["runs"]

        self.stdout.write(f"Ma'lumot: {employees} faol xodim, {events} hodisa. Har endpoint {runs} marta chaqiriladi.\n")

        connection.ensure_connection()  # ulanish vaqti o'lchovga kirmasin

        results = [
            self._measure(
                "Kunlik", DailyAttendanceView.as_view(), "/api/attendance/daily",
                {"date": day.isoformat()}, DAILY_LIMIT_MS, runs,
            ),
            self._measure(
                "Oylik", MonthlyAttendanceView.as_view(), "/api/attendance/monthly",
                {"month": month}, MONTHLY_LIMIT_MS, runs,
            ),
        ]

        if not all(results):
            raise CommandError("Maqsadga erishilmadi.")

    def _measure(self, label, view, url, params, limit_ms, runs):
        factory = APIRequestFactory()
        timings = []
        queries = size = rows = None

        for i in range(runs):
            request = factory.get(url, params)
            # Autentifikatsiyani chetlab o'tamiz: o'lchov view tezligi uchun.
            # Saqlanmagan foydalanuvchi, shuning uchun qo'shimcha DB so'rovi yo'q.
            force_authenticate(request, user=get_user_model()(is_staff=True))
            with CaptureQueriesContext(connection) as ctx:
                started = perf_counter()
                response = view(request)
                response.render()  # JSON yasash ham o'lchovga kiradi
                elapsed_ms = (perf_counter() - started) * 1000
            if response.status_code != 200:
                raise CommandError(f"{label}: kutilmagan javob {response.status_code}: {response.data}")
            timings.append(elapsed_ms)
            if i == 0:
                queries = len(ctx)
                size = len(response.content)
                rows = len(response.data["results"])

        cold, warm = timings[0], timings[1:] or timings
        worst = max(timings)
        ok = worst < limit_ms

        self.stdout.write(f"{label} hisobot ({params}):")
        self.stdout.write(f"  qatorlar: {rows}, javob hajmi: {size / 1024:.0f} KB, DB so'rovlari: {queries}")
        self.stdout.write(
            f"  birinchi chaqiruv: {cold:.0f} ms | keyingilar: o'rtacha {mean(warm):.0f} ms, "
            f"eng yomoni {max(warm):.0f} ms"
        )
        verdict = f"maqsad < {limit_ms} ms"
        if ok:
            self.stdout.write(self.style.SUCCESS(f"  OK, {verdict} (eng yomon natija {worst:.0f} ms)\n"))
        else:
            self.stdout.write(self.style.ERROR(f"  SEKIN, {verdict} (eng yomon natija {worst:.0f} ms)\n"))
        return ok