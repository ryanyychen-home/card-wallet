from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core import signing
from django.db import IntegrityError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from .forms import StatementReviewForm, StatementUploadForm, TransactionFormSet, validate_statement_pdf
from .imports import discard_draft, expire_drafts, make_draft, save_review
from .models import Card, Statement, StatementDraft
from .statement_parser import PARSER_VERSION, StatementParseError, card_identity_warnings

BULK_CONFIRM_SALT = "wallet.confirm-uploaded-statements"


def owned_draft(request, pk):
    draft = get_object_or_404(StatementDraft.objects.select_related("card"), pk=pk, card__owner=request.user)
    if draft.expires_at <= timezone.now():
        discard_draft(draft)
        raise Http404("This preview expired. Upload the statement again.")
    return draft


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def upload(request):
    expire_drafts()
    form = StatementUploadForm(
        request.POST if request.method == "POST" else None, request.FILES or None,
        owner=request.user, initial={"card": request.GET.get("card")},
    )
    if getattr(request, "statement_upload_too_large", False):
        form.add_error("pdf", request.statement_upload_error)
    if request.method == "POST" and form.is_valid():
        results = []
        files = form.cleaned_data["pdf"]
        for pdf in files:
            item = {"filename": pdf.name}
            try:
                validate_statement_pdf(pdf)
                draft = make_draft(
                    form.cleaned_data["card"], pdf.read(), form.cleaned_data["closing_date"],
                    password=form.cleaned_data["pdf_password"],
                )
                item["draft"] = draft
                draft.identity_warnings = card_identity_warnings(draft.extracted, draft.card)
            except (StatementParseError, ValidationError) as error:
                item["error"] = " ".join(error.messages) if isinstance(error, ValidationError) else str(error)
            finally:
                pdf.close()
            results.append(item)
        if len(results) == 1:
            if "draft" in results[0]:
                return redirect("wallet:statement_review", pk=results[0]["draft"].pk)
            form.add_error("pdf", results[0]["error"])
        else:
            return render(request, "wallet/statement_batch.html", {
                "results": results, "card": form.cleaned_data["card"],
                "ready_count": len({item["draft"].pk for item in results if "draft" in item}),
                "error_count": sum("error" in item for item in results),
            })
    return render(request, "wallet/statement_upload.html", {"form": form})


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def review(request, pk):
    draft = owned_draft(request, pk)
    if draft.saved_statement_id:
        try:
            discard_draft(draft)
        except OSError:
            messages.warning(request, "Statement saved. PDF deletion is pending a cleanup retry.")
        return redirect("wallet:statements")
    initial_rows = draft.extracted["rows"]
    form = StatementReviewForm(request.POST if request.method == "POST" else None, initial=draft.extracted)
    identity_warnings = card_identity_warnings(draft.extracted, draft.card)
    if identity_warnings:
        form.fields["identity_confirmed"].required = True
    formset = TransactionFormSet(request.POST if request.method == "POST" else None, initial=initial_rows, prefix="tx")
    if request.method == "POST":
        valid_meta, valid_rows = form.is_valid(), formset.is_valid()
        if valid_meta and valid_rows:
            if formset.initial_form_count() != len(initial_rows) or formset.total_form_count() < len(initial_rows):
                form.add_error(None, "The preview row count changed unexpectedly. Reload the page and try again.")
            else:
                try:
                    save_review(draft.pk, request.user, form.cleaned_data, formset.forms)
                except IntegrityError:
                    form.add_error(None, "This file or statement period has already been imported for this card. Cancel this preview to avoid duplicates.")
                except StatementParseError as error:
                    form.add_error(None, str(error))
                else:
                    try:
                        discard_draft(draft)
                    except OSError:
                        messages.warning(request, "Statement saved. PDF deletion is pending a cleanup retry.")
                    else:
                        messages.success(request, "Statement saved. The original PDF was deleted.")
                    return redirect("wallet:statements")
    return render(request, "wallet/statement_review.html", {
        "draft": draft, "form": form, "formset": formset, "identity_warnings": identity_warnings,
    })


@never_cache
@require_POST
def cancel(request, pk):
    draft = owned_draft(request, pk)
    try:
        discard_draft(draft)
    except OSError:
        messages.error(request, "The PDF could not be deleted yet. Please retry cancellation.")
        return redirect("wallet:statement_review", pk=pk)
    messages.success(request, "Preview discarded and PDF deleted.")
    return redirect("wallet:statements")


@never_cache
@require_http_methods(["GET"])
def statements(request):
    expire_drafts()
    cards = Card.objects.filter(owner=request.user)
    card = None
    selected_card = request.GET.get("card", "")
    saved = Statement.objects.filter(card__owner=request.user).select_related("card")
    if selected_card:
        if not selected_card.isascii() or not selected_card.isdigit() or len(selected_card) > 18:
            raise Http404("Card not found.")
        card = get_object_or_404(cards, pk=int(selected_card))
        saved = saved.filter(card=card)
    drafts = list(StatementDraft.objects.filter(card__owner=request.user, saved_statement__isnull=True).select_related("card"))
    for draft in drafts:
        draft.identity_warnings = card_identity_warnings(draft.extracted, draft.card)
    return render(request, "wallet/statements.html", {
        "statements": saved,
        "drafts": drafts, "cards": cards, "card": card,
    })


@never_cache
@require_http_methods(["GET", "POST"])
def confirm_all(request):
    if request.method == "POST":
        try:
            selection = signing.loads(request.POST.get("selection", ""), salt=BULK_CONFIRM_SALT, max_age=900)
            if selection["owner"] != request.user.pk or not isinstance(selection["drafts"], list):
                raise signing.BadSignature()
            ids = selection["drafts"]
            if len(ids) > 200 or request.POST.get("confirm") != "yes":
                raise signing.BadSignature()
        except (signing.BadSignature, KeyError, TypeError):
            messages.error(request, "The confirmation expired or was incomplete. Please confirm the current upload list again.")
            return redirect("wallet:statement_confirm_all")
        drafts = StatementDraft.objects.filter(
            pk__in=ids, card__owner=request.user, saved_statement__isnull=True,
        ).select_related("card").order_by("created_at")
        saved = deleted = 0
        failures = []
        for draft in drafts:
            try:
                if draft.expires_at <= timezone.now():
                    raise StatementParseError("This preview has expired; upload it again.")
                if draft.extracted.get("parser_version") != PARSER_VERSION:
                    raise StatementParseError("Re-upload this PDF to refresh its older parser preview.")
                if card_identity_warnings(draft.extracted, draft.card):
                    raise StatementParseError("Card mismatch: review and confirm this statement individually.")
                metadata = StatementReviewForm({**draft.extracted, "reviewed": True})
                rows = draft.extracted["rows"]
                data = {"tx-TOTAL_FORMS": len(rows), "tx-INITIAL_FORMS": len(rows)}
                for index, row in enumerate(rows):
                    data.update({f"tx-{index}-{key}": value for key, value in row.items()})
                transactions = TransactionFormSet(data, initial=rows, prefix="tx")
                if not metadata.is_valid() or not transactions.is_valid():
                    raise StatementParseError("Some dates or transaction fields need individual correction.")
                save_review(draft.pk, request.user, metadata.cleaned_data, transactions.forms)
                saved += 1
            except (StatementParseError, IntegrityError) as error:
                reason = str(error) if isinstance(error, StatementParseError) else "This statement duplicates a saved file or overlaps a saved period."
                failures.append(f"{draft.card.name}, closing {draft.extracted.get('period_end', 'unknown')}: {reason}")
                continue
            except StatementDraft.DoesNotExist:
                continue  # Another request already processed this preview.
            try:
                discard_draft(draft)
                deleted += 1
            except OSError:
                pass  # The saved draft remains tracked for cleanup retry.
        if saved:
            messages.success(request, f"Saved {saved} statement(s). Deleted {deleted} original PDF(s).")
        if saved > deleted:
            messages.warning(request, f"PDF deletion is pending a cleanup retry for {saved - deleted} saved statement(s).")
        if failures:
            messages.warning(request, f"{len(failures)} statement(s) need attention and remain in the review queue. {failures[0]}")
        if not saved and not failures:
            messages.info(request, "There are no remaining statements from that selection to save.")
        return redirect("wallet:statements")
    drafts = list(StatementDraft.objects.filter(
        card__owner=request.user, saved_statement__isnull=True, expires_at__gt=timezone.now(),
    ).select_related("card").order_by("created_at")[:200])
    for draft in drafts:
        draft.identity_warnings = card_identity_warnings(draft.extracted, draft.card)
    return render(request, "wallet/statement_confirm_all.html", {
        "drafts": drafts,
        "transaction_count": sum(len(draft.extracted.get("rows", [])) for draft in drafts),
        "selection": signing.dumps({"owner": request.user.pk, "drafts": [str(draft.pk) for draft in drafts]}, salt=BULK_CONFIRM_SALT),
    })


@never_cache
@require_http_methods(["GET"])
def detail(request, pk):
    statement = get_object_or_404(Statement.objects.select_related("card"), pk=pk, card__owner=request.user)
    return redirect("wallet:card_transactions", pk=statement.card_id)
