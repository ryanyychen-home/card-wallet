"""Private draft lifecycle and atomic imports."""

from datetime import timedelta
from decimal import Decimal
import hashlib
import uuid

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from .models import Statement, StatementDraft, Transaction
from .annual_fees import update_expected_annual_fee
from .pdf import parse_pdf
from .statement_parser import PARSER_VERSION, StatementParseError, card_identity_warnings


def discard_draft(draft):
    # Delete bytes first. On a storage failure the DB row remains for retry.
    draft.pdf.delete(save=False)
    draft.delete()


def expire_drafts():
    count = 0
    for draft in StatementDraft.objects.filter(expires_at__lte=timezone.now()).iterator():
        try:
            discard_draft(draft)
            count += 1
        except OSError:
            continue
    return count


@sensitive_variables("password", "data")
def make_draft(card, data, closing_hint=None, *, password=""):
    digest = hashlib.sha256(data).hexdigest()
    if Statement.objects.filter(card=card, fingerprint=digest).exists():
        raise StatementParseError("This PDF has already been imported for this card.")
    existing = StatementDraft.objects.filter(card=card, fingerprint=digest, expires_at__gt=timezone.now()).first()
    if existing and existing.extracted.get("parser_version") == PARSER_VERSION:
        return existing
    extracted = parse_pdf(data, card.issuer, closing_hint, password=password)
    if existing:
        existing.extracted = extracted
        existing.save(update_fields=["extracted"])
        return existing
    draft = StatementDraft(
        card=card, fingerprint=digest, extracted=extracted,
        expires_at=timezone.now() + timedelta(hours=24),
    )
    # Never use the original filename (which can contain personal information).
    draft.pdf.save(f"{uuid.uuid4().hex}.pdf", ContentFile(data), save=False)
    try:
        draft.save()
    except Exception:
        draft.pdf.delete(save=False)
        raise
    return draft


def reconcile(metadata, rows):
    opening = metadata.get("opening_balance")
    closing = metadata.get("closing_balance")
    total = sum((Decimal(row["amount"]) for row in rows), Decimal("0.00"))
    if opening in (None, "") or closing in (None, ""):
        return {"total": total, "difference": None, "matches": False}
    difference = Decimal(opening) + total - Decimal(closing)
    return {"total": total, "difference": difference, "matches": difference == 0}


def save_review(draft_id, owner, metadata, row_forms):
    with transaction.atomic():
        draft = StatementDraft.objects.select_for_update().select_related("card").get(pk=draft_id, card__owner=owner)
        if draft.saved_statement_id:
            return draft.saved_statement
        if draft.expires_at <= timezone.now():
            raise StatementParseError("This preview has expired. Upload the PDF again.")
        if card_identity_warnings(draft.extracted, draft.card) and not metadata.get("identity_confirmed"):
            raise StatementParseError("Card mismatch: review the warning and confirm that this statement belongs to the selected card.")
        if Statement.objects.filter(
            card=draft.card, period_start__lte=metadata["period_end"],
            period_end__gte=metadata["period_start"],
        ).exists():
            raise StatementParseError("This statement period overlaps a saved statement for this card. Cancel this preview to avoid duplicate transactions.")
        statement = Statement.objects.create(
            card=draft.card, fingerprint=draft.fingerprint,
            parser_version=draft.extracted["parser_version"],
            **{key: metadata[key] for key in ["period_start", "period_end", "due_date", "opening_balance", "closing_balance"]},
        )
        originals = draft.extracted["rows"]
        transactions = []
        for index, form in enumerate(row_forms):
            row = form.cleaned_data
            if not row or row.get("DELETE"):
                continue
            original = originals[index] if index < len(originals) else None
            transactions.append(Transaction(
                statement=statement,
                **{key: row[key] for key in ["transaction_date", "posted_date", "description", "amount", "kind"]},
                original_description=original["description"] if original else row["description"],
                source_page=original["source_page"] if original else 0,
            ))
        Transaction.objects.bulk_create(transactions)
        update_expected_annual_fee(draft.card)
        draft.saved_statement = statement
        draft.save(update_fields=["saved_statement"])
    return statement
