# Django ishga tushganda Celery ilovasi ham yuklansin.
from .celery import app as celery_app

__all__ = ("celery_app",)