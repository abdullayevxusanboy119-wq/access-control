import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("config")
# Sozlamalar settings.py dan, CELERY_ bilan boshlanganlari olinadi.
app.config_from_object("django.conf:settings", namespace="CELERY")
# Har bir ilovadagi tasks.py ni o'zi topadi.
app.autodiscover_tasks()