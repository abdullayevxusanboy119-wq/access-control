# Kirish nazorati xizmati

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