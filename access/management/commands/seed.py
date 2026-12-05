import random
import secrets
import uuid
from datetime import datetime, time, timedelta
from time import perf_counter

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from access.models import AccessGrant, Batch, Department, Employee, PassEvent, Terminal
from access.rules import TASHKENT

# Seed ma'lumotlarini boshqalaridan ajratish uchun prefikslar.
# --reset faqat shu prefiksli yozuvlarni o'chiradi.
EMPLOYEE_PREFIX = "SEED"
TERMINAL_PREFIX = "SEED-"

# Yetim kirish: kirish bor, chiqish yo'q kunlar ulushi.
ORPHAN_CHANCE = 0.03

DEPARTMENTS = ["Savdo", "Ombor", "Ishlab chiqarish", "Buxgalteriya", "Xavfsizlik"]

FIRST_NAMES = [
    "Abdulla", "Aziz", "Bobur", "Dilshod", "Farhod", "Jasur", "Sardor",
    "Otabek", "Rustam", "Sherzod", "Timur", "Ulugbek", "Umid", "Zafar",
    "Dilnoza", "Madina", "Nilufar", "Malika", "Gulnora", "Shahnoza",
    "Zilola", "Feruza", "Kamola", "Sevara", "Lola",
]
LAST_NAMES = [
    "Karimov", "Rahimov", "Aliyev", "Yusupov", "Tursunov", "Ergashev",
    "Qodirov", "Nazarov", "Saidov", "Ismoilov", "Abdullayev", "Hasanov",
    "Mirzayev", "Normatov", "Sobirov", "Xolmatov", "Umarov", "Jalilov",
    "Rasulov", "Botirov",
]

# 10 ta terminal: 3 ta faqat kirish, 3 ta faqat chiqish, 4 ta ikki tomonlama.
TERMINALS = (
    [(f"{TERMINAL_PREFIX}{n:02d}", f"Kirish {n}", Terminal.Direction.IN) for n in (1, 2, 3)]
    + [(f"{TERMINAL_PREFIX}{n:02d}", f"Chiqish {n - 3}", Terminal.Direction.OUT) for n in (4, 5, 6)]
    + [(f"{TERMINAL_PREFIX}{n:02d}", f"Umumiy {n - 6}", Terminal.Direction.BOTH) for n in (7, 8, 9, 10)]
)


def is_night_shift(index):
    """Har o'ninchi xodim tungi smenada ishlaydi."""
    return index % 10 == 9


def local_dt(day, hour, minute, shift_minutes):
    """Toshkent vaqti bo'yicha aware datetime: kun + soat:daqiqa + siljish."""
    base = datetime.combine(day, time(hour, minute), tzinfo=TASHKENT)
    return base + timedelta(minutes=shift_minutes)


class Command(BaseCommand):
    help = "Tezlikni o'lchash uchun sinov ma'lumotlarini yaratadi: xodimlar, terminallar, hodisalar."

    def add_arguments(self, parser):
        parser.add_argument("--employees", type=int, default=500)
        parser.add_argument("--days", type=int, default=30)
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Avval oldingi seed ma'lumotlarini o'chiradi, keyin qaytadan yaratadi.",
        )

    def handle(self, *args, **options):
        started = perf_counter()

        with transaction.atomic():
            if options["reset"]:
                self._reset()
            elif Employee.objects.filter(employee_no__startswith=EMPLOYEE_PREFIX).exists():
                self.stdout.write(
                    self.style.WARNING(
                        "Seed ma'lumotlari allaqachon bor. "
                        "Qaytadan yaratish uchun: python manage.py seed --reset"
                    )
                )
                return
            stats = self._create(options["employees"], options["days"])

        elapsed = perf_counter() - started
        self.stdout.write(self.style.SUCCESS(
            f"Tayyor ({elapsed:.1f} s): "
            f"{stats['employees']} xodim, {stats['terminals']} terminal, "
            f"{stats['grants']} ruxsat, {stats['events']} hodisa "
            f"(shundan {stats['orphans']} kunda chiqish yo'q)."
        ))

    def _reset(self):
        # Tartib muhim: PassEvent va Batch terminalga PROTECT bilan bog'langan,
        # shuning uchun terminaldan oldin ular o'chiriladi.
        PassEvent.objects.filter(terminal__serial__startswith=TERMINAL_PREFIX).delete()
        Batch.objects.filter(terminal__serial__startswith=TERMINAL_PREFIX).delete()
        Employee.objects.filter(employee_no__startswith=EMPLOYEE_PREFIX).delete()
        Terminal.objects.filter(serial__startswith=TERMINAL_PREFIX).delete()

    def _create(self, employee_count, day_count):
        # Qat'iy random: har gal aynan bir xil ma'lumot chiqadi.
        rng = random.Random(42)

        departments = [Department.objects.get_or_create(name=name)[0] for name in DEPARTMENTS]

        terminals = Terminal.objects.bulk_create(
            [
                Terminal(serial=serial, name=name, direction=direction, secret=secrets.token_hex(16))
                for serial, name, direction in TERMINALS
            ]
        )

        employees = []
        for i in range(employee_count):
            first = FIRST_NAMES[i % len(FIRST_NAMES)]
            last = LAST_NAMES[(i // len(FIRST_NAMES)) % len(LAST_NAMES)]
            employees.append(
                Employee(
                    employee_no=f"{EMPLOYEE_PREFIX}{i + 1:04d}",
                    full_name=f"{first} {last}",
                    department=departments[i % len(departments)],
                )
            )
        Employee.objects.bulk_create(employees)

        grants = []
        for i, employee in enumerate(employees):
            for terminal in terminals:
                if is_night_shift(i):
                    # Har kuni, 18:00 dan 08:00 gacha (tungi oyna).
                    grants.append(AccessGrant(
                        employee=employee, terminal=terminal,
                        weekdays=None, time_from=time(18, 0), time_to=time(8, 0),
                    ))
                else:
                    # Dushanbadan jumagacha, 06:00 dan 22:00 gacha.
                    grants.append(AccessGrant(
                        employee=employee, terminal=terminal,
                        weekdays=[1, 2, 3, 4, 5], time_from=time(6, 0), time_to=time(22, 0),
                    ))
        AccessGrant.objects.bulk_create(grants, batch_size=5000)

        now = timezone.now()
        today = now.astimezone(TASHKENT).date()
        events = []
        orphans = 0

        def make_event(employee, direction, occurred_at):
            # Yo'nalishga mos terminalni tanlaymiz: "in" uchun IN yoki BOTH.
            options = [t for t in terminals if t.direction in (direction, Terminal.Direction.BOTH)]
            return PassEvent(
                terminal=rng.choice(options),
                employee=employee,
                employee_no=employee.employee_no,
                event_id=uuid.UUID(int=rng.getrandbits(128), version=4),
                occurred_at=occurred_at,
                received_at=occurred_at + timedelta(seconds=rng.randint(1, 5)),
                direction=direction,
                result=PassEvent.Result.ALLOWED,
            )

        for i, employee in enumerate(employees):
            night = is_night_shift(i)
            for back in range(day_count, 0, -1):
                day = today - timedelta(days=back)

                if night:
                    in_at = local_dt(day, 21, 0, rng.randint(-30, 45))
                    # Chiqish ertasi kuni ertalab.
                    out_at = local_dt(day + timedelta(days=1), 6, 0, rng.randint(0, 90))
                else:
                    if day.isoweekday() > 5:  # shanba, yakshanba: dam olish
                        continue
                    in_at = local_dt(day, 9, 0, rng.randint(-40, 90))
                    out_at = local_dt(day, 18, 0, rng.randint(-20, 120))

                events.append(make_event(employee, PassEvent.Direction.IN, in_at))

                if out_at > now:  # smena hali tugamagan
                    continue
                if rng.random() < ORPHAN_CHANCE:
                    orphans += 1
                    continue
                events.append(make_event(employee, PassEvent.Direction.OUT, out_at))

        PassEvent.objects.bulk_create(events, batch_size=5000)

        return {
            "employees": len(employees),
            "terminals": len(terminals),
            "grants": len(grants),
            "events": len(events),
            "orphans": orphans,
        }