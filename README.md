# Kirish nazorati xizmati

Terminallardan kelgan o'tish hodisalarini qabul qiladi, qoidalar bo'yicha tekshiradi
(ruxsat berildi yoki rad etildi) va xodimlarning kunlik/oylik davomat hisobotini beradi.

## Autentifikatsiya

Ikki xil kirish usuli bor:

**1. Terminal (HMAC imzo).** Terminal hodisalarni yuborganda uchta sarlavha jo'natadi:
`X-Terminal-Serial`, `X-Timestamp`, `X-Signature`.
Imzo: `hex(HMAC-SHA256(secret, X-Timestamp + "." + xom so'rov tanasi))`.

- Vaqt farqi 5 daqiqadan oshsa, so'rov rad etiladi (qayta yuborishdan himoya).
- Imzo `hmac.compare_digest` bilan solishtiriladi (vaqt bo'yicha hujumdan himoya).
- Har qanday xatoda (terminal yo'q, imzo noto'g'ri, vaqt eskirgan) bir xil javob qaytadi:
  401 `invalid_credentials`. Sababni oshkor qilmaymiz.
- `Terminal.secret` ochiq matnda saqlanadi, chunki HMAC hisoblash uchun serverga
  asl kalit kerak (parol kabi xeshlab bo'lmaydi). Bu ongli qaror.

**2. Admin (JWT).** Hisobotlar, hodisalarni bekor qilish va Admin API faqat admin
(`is_staff`) uchun.

- Token olish: `POST /api/auth/token`, yangilash: `POST /api/auth/token/refresh`.
- Access token 30 daqiqa, refresh token 1 kun amal qiladi.
- Standart ruxsat `IsAdminUser`: yangi endpoint yozilib, ruxsat belgilanmay qolsa ham
  u yopiq bo'ladi. Terminal endpointi o'z HMAC autentifikatsiyasini ishlatadi va
  `permission_classes = []` bilan ochiq qoldirilgan.
- Hodisani bekor qilganda `cancelled_by` ga so'rovni yuborgan admin yoziladi.

## Admin API

Barcha endpointlar JWT bilan, faqat admin uchun. URL oxirida `/` yo'q.

| Resurs | Endpointlar |
|---|---|
| Bo'limlar | `/api/departments` |
| Xodimlar | `/api/employees` |
| Terminallar | `/api/terminals` |
| Kirish huquqlari | `/api/access-grants` |
| Hodisalar (faqat o'qish) | `GET /api/events` |
| Hodisani bekor qilish | `POST /api/events/{id}/cancel` |
| Terminal kalitini almashtirish | `POST /api/terminals/{id}/rotate-secret` |

Qarorlar:

- **Terminal secret** oddiy javoblarda ko'rinmaydi. U faqat terminal yaratilganda
  va `rotate-secret` javobida bir marta ko'rsatiladi. Yo'qolsa, yangisi yaratiladi.
- **O'chirish.** Bog'liq hodisasi bor bo'lim, xodim yoki terminalni o'chirib bo'lmaydi
  (hodisalar tarixi saqlanishi kerak, FK `PROTECT`). Bunda 500 emas, 409
  `has_related_records` qaytadi.
- **Hodisalar ro'yxati** cursor pagination bilan (`-occurred_at`, `-id`).
  Hodisalar doim qo'shilib turadi, oddiy sahifalashda yozuvlar siljib takrorlanardi
  yoki tushib qolardi. Filtr qiymati yaroqsiz bo'lsa, 400 qaytadi.
  Terminal `select_related` bilan olinadi, shuning uchun so'rovlar soni hodisalar
  soniga bog'liq emas.
- **Bekor qilish.** `{id}` bu `PassEvent.id`. Bekor qilish bitta atomik
  `UPDATE ... WHERE cancelled_at IS NULL` bilan bajariladi, ikki admin bir vaqtda
  bosganda ham faqat bittasi yozadi. Allaqachon bekor qilingan bo'lsa, javobda
  `"already": true`. Sabab (`reason`) bo'sh bo'lsa 400, hodisa topilmasa 404.

## Celery va Redis (asinxron qabul qilish)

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
| 401 `invalid_credentials` | Imzo, terminal yoki vaqt noto'g'ri |
| 429 + `Retry-After` | Terminal daqiqalik limitdan oshdi |
| 503 `queue_unavailable` | Navbatga (Redis) yozib bo'lmadi |
| 404 `batch_not_found` | Paket yo'q yoki boshqa terminalniki |

- **Faqat o'z paketi.** Terminal boshqa terminalning paketini ko'ra olmaydi. Begona
  va mavjud bo'lmagan paket uchun bir xil 404 qaytadi (paket borligini oshkor qilmaymiz).
- **Navbat ishlamasa** (Redis yo'q), yaratilgan `Batch` o'chiriladi va 503 qaytadi.
  Terminal keyinroq qayta yuboradi, bazada osilib qolgan paket qolmaydi.
- **Failed paket.** `error` maydonida faqat `processing_failed` ko'rinadi, ichki xato
  matni tashqariga chiqmaydi.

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
  navbatda kutgan vaqt hisobga kirmaydi.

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
Windows'da worker: `celery -A config worker -P solo`.
Testlarda vazifalar darhol, bir xil jarayonda bajariladi (eager rejim) va Redis
o'rniga `fakeredis` ishlatiladi.

**Tekshirilmaganlar (halol qayd):** haqiqiy Redis navbati va haqiqiy Celery worker
lokal mashinada ishga tushirilmagan (Windows'da Redis yo'q, Docker WSL xatosi sababli
ishlamaydi). Asinxron mantiq eager rejim va `fakeredis` bilan testlangan. Haqiqiy navbat
orqali ishlash tekshirilmagan.

## Tezlik o'lchovlari

Ma'lumot: `python manage.py seed` (500 xodim, 10 terminal, 22 468 hodisa, 30 kun).
O'lchov: `python manage.py measure` (har endpoint 10 marta, view darajasida, JSON yasash kiradi,
HTTP server va tarmoq vaqti kirmaydi).

| Hisobot | Qatorlar | DB so'rovlari | Birinchi chaqiruv | Keyingilar (o'rtacha / eng yomon) | Maqsad |
|---|---|---|---|---|---|
| Kunlik (2026-12-04) | 500 | 2 | 44 ms | 20 ms / 24 ms | < 300 ms |
| Oylik (2026-11) | 500 | 2 | 174 ms | 154 ms / 185 ms | < 2 s |

Mashina: Windows, lokal PostgreSQL 18, Python 3.13. Natijalar mashinaga bog'liq va
har ishga tushirishda biroz o'zgaradi.
DB so'rovlari soni xodimlar soniga bog'liq emas: bitta so'rov xodimlar uchun,
bittasi hodisalar uchun (`values_list`), qolgani Python'da hisoblanadi.