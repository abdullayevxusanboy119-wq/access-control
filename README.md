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

## Tezlik o'lchovlari

Ma'lumot: `python manage.py seed` (500 xodim, 10 terminal, 22 468 hodisa, 30 kun).
O'lchov: `python manage.py measure` (har endpoint 10 marta, view darajasida, JSON yasash kiradi,
HTTP server va tarmoq vaqti kirmaydi).

| Hisobot | Qatorlar | DB so'rovlari | Birinchi chaqiruv | Keyingilar (o'rtacha / eng yomon) | Maqsad |
|---|---|---|---|---|---|
| Kunlik (2026-12-03) | 500 | 2 | 31 ms | 14 ms / 18 ms | < 300 ms |
| Oylik (2026-11) | 500 | 2 | 84 ms | 85 ms / 99 ms | < 2 s |

Mashina: Windows, lokal PostgreSQL 18, Python 3.13. Natijalar mashinaga bog'liq.
DB so'rovlari soni xodimlar soniga bog'liq emas: bitta so'rov xodimlar uchun,
bittasi hodisalar uchun (`values_list`), qolgani Python'da hisoblanadi.