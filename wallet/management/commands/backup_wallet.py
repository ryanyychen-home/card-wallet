import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Make a consistent SQLite backup and retain the latest 30 snapshots."

    def handle(self, *args, **options):
        directory = settings.DATA_DIR / "backups"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        target = directory / (datetime.now(timezone.utc).strftime("wallet-%Y%m%dT%H%M%SZ") + ".sqlite3")
        with closing(sqlite3.connect(settings.DATABASES["default"]["NAME"])) as source, closing(sqlite3.connect(target)) as dest:
            source.backup(dest)
            if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise CommandError("Backup integrity check failed.")
        target.chmod(0o600)
        for old in sorted(directory.glob("wallet-*.sqlite3"), reverse=True)[30:]:
            old.unlink()
        self.stdout.write("Backup created and verified.")
