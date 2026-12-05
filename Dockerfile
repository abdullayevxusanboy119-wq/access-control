# Python 3.13 (lokal muhit bilan bir xil), kichik image
FROM python:3.13-slim

# .pyc fayllar yozilmasin, log darhol chiqsin (docker logs uchun muhim)
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Avval faqat requirements: kod o'zgarganda paketlar qayta o'rnatilmaydi (kesh)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Keyin loyiha kodi (.env va .venv .dockerignore bilan chiqarib tashlangan)
COPY . .

# Root bo'lmagan foydalanuvchi: hujum bo'lsa zarar kichikroq
RUN adduser --disabled-password --no-create-home app
USER app

EXPOSE 8000

# Standart buyruq: veb-server. Worker buyrug'i docker-compose.yml da almashtiriladi.
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3"]