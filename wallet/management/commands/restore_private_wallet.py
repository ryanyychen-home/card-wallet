"""Restore a local owner-scoped export into a new, otherwise empty deployment."""
import json
import sys

from django.contrib.auth import get_user_model
from django.core import serializers
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from wallet.models import Card


class Command(BaseCommand):
    help = "Read a private JSON restore packet from stdin; never prints credentials."

    def handle(self, *args, **options):
        packet = json.load(sys.stdin)
        username, password = packet["username"], packet["password"]
        records = packet["records"]
        allowed = {"wallet.card", "wallet.statement", "wallet.transaction", "wallet.merchantcategoryrule", "wallet.benefitcreditstate"}
        if any(record.get("model") not in allowed for record in records):
            raise CommandError("Export contains unsupported records.")
        with transaction.atomic():
            User = get_user_model()
            if User.objects.exists() or Card.objects.exists():
                raise CommandError("Restore requires an empty deployment; existing data was not modified.")
            user = User.objects.create_user(username=username, password=password)
            for record in records:
                if record["model"] in {"wallet.card", "wallet.merchantcategoryrule"}:
                    record["fields"]["owner"] = user.pk
            for record in serializers.deserialize("json", json.dumps(records)):
                record.save()
        self.stdout.write(f"Created personal account and restored {len(records)} wallet records.")
