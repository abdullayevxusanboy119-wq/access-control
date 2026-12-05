from celery import shared_task
from django.utils import timezone

from .models import Batch
from .services import process_batch


@shared_task(acks_late=True, reject_on_worker_lost=True)
def process_batch_task(batch_id):
    """Paketni orqa fonda qayta ishlaydi. Navbatga faqat batch_id keladi."""
    batch = Batch.objects.select_related("terminal").get(pk=batch_id)

    if batch.status == Batch.Status.DONE:
        return  # xabar ikki marta yetib kelgan bo'lsa, qayta ishlamaymiz

    batch.status = Batch.Status.PROCESSING
    batch.save(update_fields=["status"])

    try:
        # now = paket qabul qilingan vaqt: navbatda kutgan vaqt natijaga ta'sir qilmasin.
        results = process_batch(batch.terminal, batch.payload, now=batch.created_at)
    except Exception as exc:
        batch.status = Batch.Status.FAILED
        batch.error = str(exc)[:200]
        batch.finished_at = timezone.now()
        batch.save(update_fields=["status", "error", "finished_at"])
        raise

    batch.results = results
    batch.status = Batch.Status.DONE
    batch.finished_at = timezone.now()
    batch.save(update_fields=["results", "status", "finished_at"])