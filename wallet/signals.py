import logging

from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import StatementDraft


@receiver(post_delete, sender=StatementDraft)
def delete_draft_pdf(sender, instance, **kwargs):
    # Covers cascading account/card deletion too. Wait until the DB commit so a
    # rolled-back account deletion cannot destroy an otherwise valid preview.
    if not instance.pdf.name:
        return
    storage, name = instance.pdf.storage, instance.pdf.name

    def cleanup():
        try:
            storage.delete(name)
        except OSError:
            logging.getLogger(__name__).warning("Private PDF deletion failed; run statement cleanup.")

    transaction.on_commit(cleanup)
