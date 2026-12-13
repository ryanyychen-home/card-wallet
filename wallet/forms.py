from django import forms

from .models import Card
from .models import Transaction

from .pdf import MAX_PDF_BYTES
from .upload_limits import MAX_BATCH_BYTES, MAX_BATCH_FILES


class CardForm(forms.ModelForm):
    class Meta:
        model = Card
        fields = ["name", "issuer", "last_four", "network", "credit_limit", "annual_fee", "opened_on", "next_annual_fee_on", "choice_category"]
        widgets = {
            "opened_on": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "next_annual_fee_on": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "last_four": forms.TextInput(attrs={"inputmode": "numeric", "maxlength": "4"}),
        }
        help_texts = {
            "choice_category": "For BofA Customized Cash Rewards only. Record your current BofA selection; this does not change it at the bank.",
            "last_four": "Optional. Never enter a full card number or security code.",
            "network": "Choose the network printed on your card. Leave blank if unknown.",
            "annual_fee": "Annual fee in USD.",
            "credit_limit": "Optional credit limit in USD. Leave blank if unknown.",
            "next_annual_fee_on": "Updated from the most recent annual-fee charge in confirmed statements. You can correct the estimate.",
        }


class MultiplePDFInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultiplePDFField(forms.FileField):
    def clean(self, data, initial=None):
        files = data if isinstance(data, (list, tuple)) else [data] if data else []
        if not files:
            raise forms.ValidationError("Choose at least one PDF statement.")
        if len(files) > MAX_BATCH_FILES:
            raise forms.ValidationError(f"Upload at most {MAX_BATCH_FILES} statements at a time.")
        if sum(pdf.size for pdf in files) > MAX_BATCH_BYTES:
            raise forms.ValidationError("The combined upload must be 50 MB or smaller.")
        return files


def validate_statement_pdf(pdf):
    if not pdf.name.lower().endswith(".pdf") or pdf.size > MAX_PDF_BYTES:
        raise forms.ValidationError("Choose a PDF statement, 10 MB or smaller.")
    header = pdf.read(5)
    pdf.seek(0)
    if header != b"%PDF-":
        raise forms.ValidationError("This file does not appear to be a PDF.")


class StatementUploadForm(forms.Form):
    card = forms.ModelChoiceField(queryset=Card.objects.none())
    pdf = MultiplePDFField(
        label="PDF statements",
        widget=MultiplePDFInput(attrs={"accept": ".pdf,application/pdf"}),
        help_text=f"Choose up to {MAX_BATCH_FILES} statements for this card (50 MB combined). Each PDF can be up to 10 MB and 50 pages. Scanned PDFs are not supported yet.",
    )
    pdf_password = forms.CharField(
        label="PDF password (if needed)", required=False, max_length=1024, strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "off"}),
        help_text="Leave blank if your PDFs open normally. Otherwise, enter the password used to open them. Used only for this upload and never saved. For different passwords, upload separate batches.",
    )
    closing_date = forms.DateField(
        required=False, widget=forms.DateInput(attrs={"type": "date"}),
        label="Closing date fallback",
        help_text="Only needed if extraction fails. Retry that single PDF with its closing date; never applied to an entire batch.",
    )

    def __init__(self, *args, owner, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["card"].queryset = Card.objects.filter(owner=owner)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("closing_date") and len(cleaned.get("pdf", [])) > 1:
            self.add_error("closing_date", "Use a closing-date fallback with only one PDF at a time. Batch dates are extracted separately from each statement.")
        return cleaned


class StatementReviewForm(forms.Form):
    identity_confirmed = forms.BooleanField(
        required=False, label="I checked the card mismatch and confirm this statement belongs to the selected card.",
    )
    period_start = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    period_end = forms.DateField(label="Closing date", widget=forms.DateInput(attrs={"type": "date"}))
    due_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    opening_balance = forms.DecimalField(required=False, max_digits=12, decimal_places=2)
    closing_balance = forms.DecimalField(required=False, max_digits=12, decimal_places=2)
    reviewed = forms.BooleanField(label="I checked these transactions and dates against my statement.")

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("period_start"), cleaned.get("period_end")
        if start and end and (end < start or (end - start).days > 62):
            raise forms.ValidationError("Choose a statement period in order, no longer than 62 days.")
        return cleaned


class TransactionReviewForm(forms.Form):
    transaction_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    posted_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    description = forms.CharField(max_length=300)
    kind = forms.ChoiceField(choices=Transaction.Kind.choices)
    amount = forms.DecimalField(max_digits=12, decimal_places=2, widget=forms.NumberInput(attrs={"step": "0.01"}))

    def clean(self):
        cleaned = super().clean()
        kind, amount = cleaned.get("kind"), cleaned.get("amount")
        if amount is not None and kind:
            if kind in {"payment", "credit"} and amount > 0:
                self.add_error("amount", "Payments and credits must be negative or zero.")
            elif kind in {"purchase", "fee", "interest"} and amount < 0:
                self.add_error("amount", "Purchases, fees, and interest must be positive or zero.")
        return cleaned


class BaseTransactionFormSet(forms.BaseFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        if not any(form.cleaned_data and not form.cleaned_data.get("DELETE") for form in self.forms):
            raise forms.ValidationError("Keep at least one transaction before saving.")


TransactionFormSet = forms.formset_factory(
    TransactionReviewForm, formset=BaseTransactionFormSet,
    extra=0, can_delete=True, max_num=500, validate_max=True, absolute_max=500,
)
