# Kirish nazorati xizmati

Terminallardan kelgan o'tish hodisalarini qabul qiladi, qoidalar bo'yicha tekshiradi
(ruxsat berildi yoki rad etildi) va xodimlarning kunlik/oylik davomat hisobotini beradi.

Texnologiyalar: Django 5.1, Django REST Framework, PostgreSQL, Celery, Redis, Docker.

## Mundarija

1. Ishga tushirish (lokal)
2. Ishga tushirish (Docker)
3. Boshlash: admin, token, terminal, hodisa yuborish
4. Autentifikatsiya
5. Admin API
6. Qoidalar va hodisalarni qayta ishlash
7. Davomat hisobotlari
8. Celery va Redis (asinxron qabul qilish)
9. Tezlik o'lchovlari
10. Testlar
11. Nima tekshirilgan, nima tekshirilmagan

## 1. Ishga tushirish (lokal)

Kerak: Python 3.13, PostgreSQL, Redis. Buyruqlar Windows PowerShell uchun.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

`.env` faylini to'ldiring (`DJANGO_SECRET_KEY`, `POSTGRES_PASSWORD` va h.k.). `.env` gitga
tushmaydi (`.gitignore`). PostgreSQL'da `.env` dagi nom bilan baza va foydalanuvchi bo'lishi
kerak. Testlar uchun foydalanuvchida `CREATEDB` huquqi kerak (Django vaqtinchalik baza yaratadi).

Migratsiya va admin:

```powershell
python manage.py migrate
python manage.py createsuperuser
```

Uchta alohida terminal kerak:

```powershell
# 1) Redis serveri (Temp papkadan: dump.rdb loyiha papkasiga tushmasin)
Set-Location $env:TEMP
redis-server

# 2) Celery worker (loyiha papkasida, venv yoqilgan)
celery -A config worker -P solo -l info

# 3) Veb-server (loyiha papkasida, venv yoqilgan)
python manage.py runserver
```

Windows'da Redis: Memurai administrator huquqisiz o'rnatilmadi (MSI xato 1603), shuning uchun
portable build ishlatilgan: `winget install taizod1024.redis-windows-fork`
(norasmiy build, faqat lokal sinash uchun). Worker `-P solo` bilan ishga tushiriladi,
chunki Windows'da standart pool ishonchsiz.

Test ma'lumotlari:

```powershell
python manage.py seed                       # 500 xodim, 10 terminal, 30 kun
python manage.py seed --reset               # eski seed ma'lumotlarini o'chirib, qayta yaratadi
python manage.py seed --employees 100 --days 7
python manage.py measure                    # hisobot tezligini o'lchaydi
```

## 2. Ishga tushirish (Docker)

```powershell
Copy-Item .env.example .env
docker compose up --build
docker compose exec web python manage.py createsuperuser
```

Xizmatlar: `db` (postgres:17-alpine), `redis` (redis:7-alpine), `web` (gunicorn, 3 worker,
migratsiyani faqat shu bajaradi), `worker` (Celery, 2 nusxa, har birida 2 jarayon).
Konteyner ichida `POSTGRES_HOST` va `REDIS_URL` compose faylida `db` va `redis` nomlariga
almashtiriladi, `.env` dagi `localhost` ta'sir qilmaydi. `.env` image ichiga kirmaydi
(`.dockerignore`), `env_file` orqali beriladi.

**Cheklovlar:** Docker fayllari yozilgan, lekin ishga tushirib ko'rilmagan (bu mashinada
WSL yuklash 403 xatosi beradi). Faqat `docker compose config --quiet` sintaksisni tasdiqlagan.
`STATIC_ROOT` sozlanmagan, shuning uchun Docker'da `/admin` sahifasi stilsiz ko'rinadi
(API'ga ta'sir qilmaydi, ongli cheklov).

## 3. Boshlash: admin, token, terminal, hodisa yuborish

Server `http://localhost:8000` da deb faraz qilinadi. Quyidagi buyruqlar PowerShell uchun yozilgan
va README yozilgandan keyin alohida yakuniy tekshiruvda qayta sinaladi (11-bo'limga qarang).

**Token olish** (admin `createsuperuser` bilan yaratilgan):

```powershell
$base = "http://localhost:8000"
$login = @{ username = "admin"; password = "PAROL" } | ConvertTo-Json
$token = (Invoke-RestMethod -Method Post -Uri "$base/api/auth/token" `
  -ContentType "application/json" -Body $login).access
$auth = @{ Authorization = "Bearer $token" }
```

**Terminal yaratish.** Javobdagi `secret` faqat bir marta ko'rsatiladi, uni saqlab qo'ying:

```powershell
$body = @{ serial = "T-100"; name = "Asosiy kirish"; direction = "in" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "$base/api/terminals" -Headers $auth `
  -ContentType "application/json" -Body $body
```

Xodim, bo'lim va kirish huquqi ham shu yo'sinda yaratiladi
(`/api/departments`, `/api/employees`, `/api/access-grants`).

**Imzo hisoblash va hodisa yuborish (PowerShell).** Imzo shu aniq jo'natiladigan matn
ustidan hisoblanadi, shuning uchun tana bir marta yasaladi va o'zgartirilmasdan yuboriladi:

```powershell
$serial = "T-100"
$secret = "TERMINAL_SECRET"
$ts = [int][DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
$eventId = [guid]::NewGuid().ToString()
$occurred = (Get-Date).AddSeconds(-5).ToString("yyyy-MM-ddTHH:mm:sszzz")
$body = '{"events":[{"event_id":"' + $eventId + '","employee_no":"E001","occurred_at":"' + $occurred + '"}]}'

$hmac = New-Object System.Security.Cryptography.HMACSHA256
$hmac.Key = [Text.Encoding]::UTF8.GetBytes($secret)
$hash = $hmac.ComputeHash([Text.Encoding]::UTF8.GetBytes("$ts.$body"))
$sig = ([BitConverter]::ToString($hash) -replace "-", "").ToLower()

$headers = @{ "X-Terminal-Serial" = $serial; "X-Timestamp" = "$ts"; "X-Signature" = $sig }
Invoke-RestMethod -Method Post -Uri "$base/api/terminal/events" -Headers $headers `
  -ContentType "application/json" -Body $body
```

Javob: `{"batch_id": "...", "status": "queued"}` (202). `direction` faqat `both`
terminal uchun majburiy (`in` yoki `out`).

**Natijani olish.** GET so'rovda tana bo'sh, imzo bo'sh matn ustidan hisoblanadi:

```powershell
$batchId = "BATCH_ID"
$ts = [int][DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
$hash = $hmac.ComputeHash([Text.Encoding]::UTF8.GetBytes("$ts."))
$sig = ([BitConverter]::ToString($hash) -replace "-", "").ToLower()
$headers = @{ "X-Terminal-Serial" = $serial; "X-Timestamp" = "$ts"; "X-Signature" = $sig }
Invoke-RestMethod -Uri "$base/api/terminal/batches/$batchId" -Headers $headers
```

**curl (Linux/macOS yoki Git Bash).** Windows PowerShell'da `curl` boshqa buyruq, u yerda
`curl.exe` yozing yoki yuqoridagi PowerShell variantini ishlating:

```bash
BODY='{"events":[{"event_id":"11111111-1111-4111-8111-111111111111","employee_no":"E001","occurred_at":"2026-12-04T09:00:00+05:00"}]}'
TS=$(date +%s)
SIG=$(printf '%s' "$TS.$BODY" | openssl dgst -sha256 -hmac "$SECRET" | awk '{print $NF}')
curl -X POST http://localhost:8000/api/terminal/events \
  -H "Content-Type: application/json" \
  -H "X-Terminal-Serial: T-100" -H "X-Timestamp: $TS" -H "X-Signature: $SIG" \
  --data-binary "$BODY"
```

**Hisobotlar** (admin tokeni bilan):

```powershell
Invoke-RestMethod -Uri "$base/api/attendance/daily?date=2026-12-04" -Headers $auth
Invoke-RestMethod -Uri "$base/api/attendance/monthly?month=2026-11&department=1" -Headers $auth
```

## 4. Autentifikatsiya

Ikki xil kirish usuli bor:

**Terminal (HMAC imzo).** Terminal uchta sarlavha jo'natadi:
`X-Terminal-Serial`, `X-Timestamp` (Unix soniyalarda, butun son), `X-Signature` (kichik harfli hex).
Imzo: `hex(HMAC-SHA256(secret, X-Timestamp + "." + xom so'rov tanasi))`.

- Vaqt farqi 5 daqiqadan oshsa, so'rov rad etiladi (qayta yuborishdan himoya).
- Imzo `hmac.compare_digest` bilan solishtiriladi (vaqt bo'yicha hujumdan himoya).
- Har qanday xatoda (terminal yo'q, imzo noto'g'ri, vaqt eskirgan) bir xil javob qaytadi:
  401 `invalid_credentials`. Sababni oshkor qilmaymiz.
- `Terminal.secret` ochiq matnda saqlanadi, chunki HMAC hisoblash uchun serverga
  asl kalit kerak (parol kabi xeshlab bo'lmaydi). Bu ongli qaror.

**Admin (JWT).** Hisobotlar, hodisalarni bekor qilish va Admin API faqat admin (`is_staff`) uchun.

- Token olish: `POST /api/auth/token`, yangilash: `POST /api/auth/token/refresh`.
- Access token 30 daqiqa, refresh token 1 kun amal qiladi.
- Standart ruxsat `IsAdminUser`: yangi endpoint yozilib, ruxsat belgilanmay qolsa ham
  u yopiq bo'ladi. Terminal endpointlari o'z HMAC autentifikatsiyasini ishlatadi va
  `permission_classes = []` bilan ochiq qoldirilgan.
- Hodisani bekor qilganda `cancelled_by` ga so'rovni yuborgan admin yoziladi.

## 5. Admin API

Barcha endpointlar JWT bilan, faqat admin uchun. URL oxirida `/` yo'q.

| Resurs | Endpointlar |
|---|---|
| Bo'limlar | `/api/departments` |
| Xodimlar | `/api/employees` (filtr: `department`, `is_active`, `employee_no`) |
| Terminallar | `/api/terminals` |
| Kirish huquqlari | `/api/access-grants` (filtr: `employee`, `terminal`) |
| Hodisalar (faqat o'qish) | `GET /api/events` |
| Hodisani bekor qilish | `POST /api/events/{id}/cancel` |
| Terminal kalitini almashtirish | `POST /api/terminals/{id}/rotate-secret` |

Qarorlar:

- **Terminal secret** oddiy javoblarda ko'rinmaydi. U faqat terminal yaratilganda
  va `rotate-secret` javobida bir marta ko'rsatiladi. Yo'qolsa, yangisi yaratiladi.
  Eski kalit almashtirilgach darhol ishlamay qoladi.
- **O'chirish.** Bog'liq hodisasi bor bo'lim, xodim yoki terminalni o'chirib bo'lmaydi
  (hodisalar tarixi saqlanishi kerak, FK `PROTECT`). Bunda 500 emas, 409
  `has_related_records` qaytadi.
- **Hodisalar ro'yxati** cursor pagination bilan (`-occurred_at`, `-id`, parametr `limit`,
  eng ko'pi 200). Hodisalar doim qo'shilib turadi, oddiy sahifalashda yozuvlar siljib
  takrorlanardi yoki tushib qolardi. Filtrlar: `employee`, `employee_no`, `terminal`,
  `direction`, `result`, `deny_reason`, `cancelled`, `occurred_from`, `occurred_to`.
  Filtr qiymati yaroqsiz bo'lsa, 400 qaytadi. Vaqt zonasiz sana Toshkent vaqti deb olinadi.
  Terminal `select_related` bilan olinadi, shuning uchun so'rovlar soni hodisalar soniga
  bog'liq emas.
- **Bekor qilish.** `{id}` bu `PassEvent.id`. Tana: `{"reason": "..."}`. Bekor qilish bitta
  atomik `UPDATE ... WHERE cancelled_at IS NULL` bilan bajariladi, ikki admin bir vaqtda
  bosganda ham faqat bittasi yozadi. Allaqachon bekor qilingan bo'lsa, javobda
  `"already": true`. Sabab bo'sh bo'lsa 400 `reason_required`, hodisa topilmasa 404.

## 6. Qoidalar va hodisalarni qayta ishlash

Hodisa paketi: `{"events": [...]}`, 1 dan 100 tagacha. Har hodisada `event_id` (UUID),
`employee_no`, `occurred_at` (vaqt zonasi bilan), `direction` (faqat `both` terminal uchun majburiy).

Qoidalar `access/rules.py` da `RULES = [(nom, funksiya), ...]` ro'yxatida. Funksiya qoida
**buzilganda** `True` qaytaradi, ro'yxat tartibida tekshiriladi, birinchi buzilgan qoida rad
sababi bo'ladi:

1. `employee_not_found`: xodim raqami bazada yo'q.
2. `employee_inactive`: xodim faol emas.
3. `no_access`: bu terminal uchun kirish huquqi yo'q.
4. `outside_schedule`: huquq bor, lekin hafta kuni yoki vaqt oynasidan tashqarida.
5. `repeat_pass`: 60 soniya ichida takroriy o'tish (faqat ruxsat berilgan va bekor
   qilinmagan oldingi o'tishlar hisobga olinadi).

Yangi qoida qo'shish: bitta funksiya yozish va ro'yxatga bitta qator qo'shish.

Qarorlar:

- **Kirish huquqi:** hafta kunlari ISO bo'yicha (1 = dushanba ... 7 = yakshanba), vaqt oynasi
  `time_from`-`time_to`. `time_from` `time_to` dan katta bo'lsa, oyna tungi (yarim tundan o'tadi).
- **Paket ichida tartib:** hodisalar `occurred_at` bo'yicha tartiblanib qayta ishlanadi
  (terminal hodisalarni tartibsiz yuborishi mumkin), natijalar esa kirish tartibida qaytariladi.
- **Bitta xato qolganini to'xtatmaydi:** yaroqsiz hodisa o'z natijasida xato bilan qaytadi,
  paketning qolgan hodisalari qayta ishlanadi.
- **Dublikat:** `(terminal, event_id)` unikal. Dublikat vaqt tekshiruvidan oldin tekshiriladi,
  shuning uchun terminal eski paketni qayta yuborsa ham xato bo'lmaydi.
- **Vaqt chegaralari:** kelajakdagi hodisa eng ko'pi 5 daqiqa, o'tmishdagi eng ko'pi 30 kun.
- **Parallellik:** xodim qatori `select_for_update` bilan qulflanadi, saqlash savepoint ichida.
  Bir vaqtda kelgan ikki hodisa takroriy o'tish qoidasini aylanib o'ta olmaydi.
  Parallel holatlar `test_concurrency.py` da `threading.Barrier` bilan tekshiriladi.

## 7. Davomat hisobotlari

- `GET /api/attendance/daily?date=YYYY-MM-DD`
- `GET /api/attendance/monthly?month=YYYY-MM`
- Ikkalasida ixtiyoriy `&department=<id>`. Yaroqsiz qiymat 400 qaytaradi.

Qarorlar:

- Sessiyalar `attendance.py` dagi toza funksiya (`build_sessions`) bilan tuziladi: kirish va
  chiqish juftlanadi. Funksiya bazaga tegmaydi, shuning uchun alohida test qilish oson.
- **16 soat qoidasi:** sessiya 16 soatdan **qat'iy uzun** bo'lsa (`> 16h`) eski deb hisoblanadi,
  tasodifan chiqish belgilanmay qolgan kirishlar keyingi kunga yopishib ketmasin.
- **Kun** kirish kuniga qarab belgilanadi (Toshkent vaqti), tungi smena kirgan kunga yoziladi.
- Bekor qilingan hodisalar hisobga olinmaydi.
- Hisobot bazaga 2 ta so'rov yuboradi (xodimlar va hodisalar), qolgani Python'da hisoblanadi.

## 8. Celery va Redis (asinxron qabul qilish)

Terminal hodisalari so'rov ichida emas, fonda (Celery worker) qayta ishlanadi.
Shunda terminal uzoq kutmaydi, katta paket ham so'rovni qotirmaydi.

**Oqim:**

1. `POST /api/terminal/events` (HMAC imzo bilan). Paket bazaga `Batch` sifatida
   saqlanadi (holati `queued`), navbatga faqat `batch_id` yuboriladi.
   Javob: 202 `{"batch_id": "...", "status": "queued"}`.
2. Worker paketni oladi, holatini `processing` qiladi, hodisalarni qayta ishlaydi
   va natijalarni `Batch.results` ga yozib, holatini `done` qiladi.
3. Terminal natijani `GET /api/terminal/batches/{batch_id}` bilan oladi.

**Batch holatlari:** `queued` (navbatda), `processing` (ishlanmoqda), `done` (tayyor,
`results` bor), `failed` (ishlov xatoga uchradi).

**Javob kodlari:**

| Kod | Qachon |
|---|---|
| 202 | Paket qabul qilindi va navbatga qo'yildi |
| 400 | Tana yaroqsiz JSON yoki hodisalar soni 1-100 oralig'ida emas |
| 401 `invalid_credentials` | Imzo, terminal yoki vaqt noto'g'ri |
| 429 + `Retry-After` | Terminal daqiqalik limitdan oshdi |
| 503 `queue_unavailable` | Navbatga (Redis) yozib bo'lmadi |
| 404 `batch_not_found` | Paket yo'q yoki boshqa terminalniki |

- **Faqat o'z paketi.** Terminal boshqa terminalning paketini ko'ra olmaydi. Begona
  va mavjud bo'lmagan paket uchun bir xil 404 qaytadi (paket borligini oshkor qilmaymiz).
- **Navbat ishlamasa** (Redis yo'q), yaratilgan `Batch` o'chiriladi va 503 qaytadi.
  Terminal keyinroq qayta yuboradi, bazada osilib qolgan paket qolmaydi.
- **Failed paket.** `error` maydonida faqat `processing_failed` ko'rinadi, ichki xato
  matni tashqariga chiqmaydi (bazada qoladi).

**Ishonchlilik:**

- `acks_late` va `reject_on_worker_lost`: worker vazifani tugatgandan keyin tasdiqlaydi.
  Worker o'rtada o'lsa, vazifa yo'qolmaydi, navbatga qaytadi.
- `worker_prefetch_multiplier = 1`: worker bitta vazifani oladi, uzoq vazifa
  boshqalarini ushlab turmaydi.
- **Idempotent.** Holati `done` bo'lgan paket qayta ishlanmaydi. Vazifa ikki marta
  kelsa ham natija o'zgarmaydi.
- **Avtomatik retry yo'q.** Xatoda holat `failed` bo'ladi va xato yuqoriga ko'tariladi.
  Terminal paketni qayta yuboradi, takroriy hodisalardan `(terminal, event_id)`
  unikal cheklovi himoya qiladi.
- Hodisalar vaqti paket yaratilgan paytga (`created_at`) nisbatan tekshiriladi,
  navbatda kutgan vaqt natijaga ta'sir qilmaydi.

**Rate limit.** Har terminal uchun daqiqasiga 600 so'rov (`RATE_LIMIT_PER_MINUTE`).
Hisob Redis'da: `INCR` + `EXPIRE` (120 soniya), kalit `rl:{terminal_id}:{daqiqa}`.

- Autentifikatsiyadan keyin ishlaydi: noto'g'ri imzoli so'rovlar hisoblanmaydi.
- POST va GET birga hisoblanadi.
- **Cheklov:** oyna qat'iy (har daqiqa yangidan boshlanadi), shuning uchun daqiqa
  chegarasida qisqa vaqt ichida limitdan 2 baravargacha so'rov o'tib ketishi mumkin.
  Sodda va tez bo'lgani uchun shu tanlandi.
- **Fail-open:** Redis ishlamasa, rate limit o'tkazib yuboriladi (xizmat to'xtamaydi).
  Lekin shu paytda navbat ham ishlamaydi, shuning uchun POST baribir 503 beradi.

**Sozlash.** Celery ham, rate limit ham bitta `REDIS_URL` dan foydalanadi (`.env`).
Testlarda vazifalar darhol, bir xil jarayonda bajariladi (eager rejim) va Redis
o'rniga `fakeredis` ishlatiladi.

## 9. Tezlik o'lchovlari

Ma'lumot: `python manage.py seed --reset` (500 xodim, 10 terminal, 22 468 hodisa, 30 kun).
O'lchov: `python manage.py measure` (har endpoint 10 marta, view darajasida, JSON yasash kiradi,
HTTP server va tarmoq vaqti kirmaydi). Natija 3 marta ishga tushirishdan olingan oraliq.

| Hisobot | Qatorlar | DB so'rovlari | Javob hajmi | Birinchi chaqiruv | Keyingilar o'rtacha | Keyingilar eng yomon | Maqsad |
|---|---|---|---|---|---|---|---|
| Kunlik (2026-12-04) | 500 | 2 | 110 KB | 25-28 ms | 15-17 ms | 18-20 ms | < 300 ms |
| Oylik (2026-11) | 500 | 2 | 83 KB | 81-111 ms | 82-85 ms | 104-106 ms | < 2 s |

Mashina: Windows, lokal PostgreSQL 18, Python 3.13. Natijalar mashinaga bog'liq va har
ishga tushirishda tebranadi (masalan, oylik hisobot bir marta 154 ms chiqqan, qayta o'lchaganda
82-85 ms), shuning uchun bitta o'lchovga emas, bir necha o'lchovga qaraladi.
DB so'rovlari soni xodimlar soniga bog'liq emas: bitta so'rov xodimlar uchun,
bittasi hodisalar uchun (`values_list`), qolgani Python'da hisoblanadi.

## 10. Testlar

```powershell
python manage.py test
```

Oxirgi to'liq ishga tushirishda 103 ta test, hammasi o'tdi. Testlar Redis serverini
talab qilmaydi (`fakeredis`), Celery vazifalari eager rejimda bajariladi, vaqt `freezegun` bilan
qotiriladi. Parallel holatlar `TransactionTestCase` + `threading.Barrier` bilan tekshiriladi.

## 11. Nima tekshirilgan, nima tekshirilmagan

**Avtomatik testlar bilan tekshirilgan:** qoidalar, imzo, davomat mantig'i, bekor qilish,
Admin API, JWT ruxsatlari, asinxron oqim (eager rejim va `fakeredis`).

**Haqiqiy Redis 8.10.3 va haqiqiy Celery worker (`-P solo`) bilan lokal qo'lda tekshirilgan**
(`check_real_queue.py` skripti):

- POST 202, holat `queued`, keyin `done`. Worker logida vazifa qabul qilinishi va
  muvaffaqiyatli tugashi ~0,14 s.
- Redis o'chiq bo'lganda POST 503 `queue_unavailable`, bazada yetim paket qolmagan
  (paketlar soni o'zgarmagan).
- Redis o'chiq bo'lganda rate limit fail-open: 500 xato bermadi.
- Redis qaytganda worker logda "Connection to broker lost" yozib, o'zi qayta ulandi.
  Qayta ulanish paytida celery/kombu ichidan AttributeError traceback chiqadi (bizning
  kodimizdan emas, zararsiz).
- Skriptda `denied / outside_schedule` natijasi to'g'ri: `SEED0001` kunduzgi xodim
  (dushanba-juma, 06:00-22:00), shanba/yakshanba yoki 22:00 dan keyin rad etiladi.

**Tekshirilmagan:**

- **Docker:** image build, konteynerlar va healthcheck ishga tushirilmagan (WSL 403).
- **README'dagi buyruqlar** (6-bo'limgacha bo'lgan PowerShell va curl misollari) yozilgan,
  lekin alohida toza muhitda sinalmagan.
- **Redis persistence:** Redis qayta ishga tushsa, navbatdagi vazifalar yo'qolishi mumkin.
- **Osilib qolgan `queued` paketlar:** Redis navbatdagi vazifani yo'qotsa, paket bazada
  `queued` holatida qoladi. Uni qayta navbatga yuboruvchi jarayon yo'q. Terminal natijani
  ola olmasa, paketni qayta yuboradi, dublikatlardan unikal cheklov himoya qiladi.
- **Worker uzilishidan keyin:** Redis uzilib qaytgandan keyin eski worker yangi vazifani
  qabul qilgani alohida tekshirilmagan (faqat qayta ulanish loglarda ko'rilgan).

**Qilinmagan:** oylik hisobotni CSV'ga eksport qilish.