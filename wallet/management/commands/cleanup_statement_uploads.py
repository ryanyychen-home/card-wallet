from django.core.management.base import BaseCommand
from django.core.files.storage import storages
from django.utils import timezone
from datetime import timedelta

from wallet.imports import discard_draft, expire_drafts
from wallet.models import StatementDraft


class Command(BaseCommand):
    help = "Delete expired statement previews and retry PDF deletion for saved imports. Run hourly."

    def handle(self, *args, **options):
        count = expire_drafts()
        for draft in StatementDraft.objects.filter(saved_statement__isnull=False).iterator():
            try:
                discard_draft(draft)
                count += 1
            except OSError:
                self.stderr.write("A private upload could not be removed; retry cleanup and check storage permissions.")
        # Recover orphan files from an interrupted process or failed cascade
        # cleanup. Only inspect our dedicated storage, never arbitrary paths.
        storage = storages["statements"]
        if storage.exists(""):
            _, files = storage.listdir("")
            referenced = set(StatementDraft.objects.values_list("pdf", flat=True))
            for name in files:
                if name.endswith(".pdf") and name not in referenced:
                    try:
                        if storage.get_modified_time(name) < timezone.now() - timedelta(hours=24):
                            storage.delete(name)
                            count += 1
                    except OSError:
                        self.stderr.write("An orphan upload could not be removed; retry cleanup.")
        self.stdout.write(f"Removed {count} private upload(s).")
