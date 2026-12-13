import json
import sqlite3
from contextlib import closing
from datetime import date
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import serializers
from django.core.management import call_command, CommandError
from django.test import SimpleTestCase, TestCase, override_settings

from .models import Card, Statement, Transaction, MerchantCategoryRule, BenefitCreditState


class RestoreTests(TestCase):
    def test_private_restore_preserves_records_changes_owner_and_rejects_overwrite(self):
        User = get_user_model()
        source_user = User.objects.create_user("source-owner")
        card = Card.objects.create(owner=source_user, name="Synthetic card", issuer="chase", credit_limit="1500.00")
        statement = Statement.objects.create(card=card, fingerprint="a"*64, period_start=date(2026, 1, 1), period_end=date(2026, 1, 31), parser_version="test")
        row = Transaction.objects.create(statement=statement, transaction_date=date(2026, 1, 20), description="Synthetic merchant", original_description="Synthetic merchant", amount="12.34", kind="purchase", source_page=1)
        rule = MerchantCategoryRule.objects.create(owner=source_user, merchant_key="b"*64, merchant_name="Synthetic merchant", category="Shopping")
        state = BenefitCreditState.objects.create(card=card, credit_key="test", allowance="50.00", used_amount="20.00", period_start=date(2026, 1, 1), period_end=date(2026, 12, 31))
        records = json.loads(serializers.serialize("json", [card, statement, row, rule, state]))
        User.objects.all().delete()
        packet = json.dumps({"username": "restored-owner", "password": "Synthetic-restore-password-821!", "records": records})
        with patch("sys.stdin", StringIO(packet)):
            call_command("restore_private_wallet", stdout=StringIO())
        restored = User.objects.get(username="restored-owner")
        self.assertTrue(restored.check_password("Synthetic-restore-password-821!"))
        self.assertFalse(restored.is_staff)
        self.assertEqual(Card.objects.get().owner_id, restored.pk)
        self.assertEqual(MerchantCategoryRule.objects.get().owner_id, restored.pk)
        self.assertEqual(str(Transaction.objects.get().amount), "12.34")
        self.assertEqual(str(BenefitCreditState.objects.get().remaining), "30.00")
        with patch("sys.stdin", StringIO(packet)), self.assertRaises(CommandError):
            call_command("restore_private_wallet", stdout=StringIO())
        self.assertEqual(Transaction.objects.count(), 1)


class BackupTests(SimpleTestCase):
    def test_sqlite_backup_is_consistent_and_retained(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source = directory / "db.sqlite3"
            with closing(sqlite3.connect(source)) as connection:
                connection.execute("CREATE TABLE sample (value TEXT)")
                connection.execute("INSERT INTO sample VALUES ('fictional')")
                connection.commit()
            with override_settings(DATA_DIR=directory, DATABASES={"default": {"NAME": source}}):
                call_command("backup_wallet", stdout=StringIO())
            backups = list((directory/"backups").glob("*.sqlite3"))
            self.assertEqual(len(backups), 1)
            with closing(sqlite3.connect(backups[0])) as backup:
                self.assertEqual(backup.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(backup.execute("SELECT value FROM sample").fetchone()[0], "fictional")
