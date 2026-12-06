from django import forms

from accounts.models import Account
from users.forms import FormControlMixin

from .models import Category, Transaction
from .csvutils import CSVFileError, parse_transactions_csv

class CategoryForm(FormControlMixin, forms.ModelForm):
    """Create: name + type. Edit: name only (the type is locked)."""

    class Meta:
        model = Category
        fields = ["name", "type"]

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.instance.user = user
        if self.instance.pk:
            del self.fields["type"]

    def clean(self):
        cleaned = super().clean()
        name = cleaned.get("name")
        type_ = cleaned.get("type") or self.instance.type
        if name and type_:
            duplicates = Category.objects.filter(
                user=self.user, type=type_, name__iexact=name
            )
            if self.instance.pk:
                duplicates = duplicates.exclude(pk=self.instance.pk)
            if duplicates.exists():
                self.add_error(
                    "name", "You already have a category with this name and type."
                )
        return cleaned


class TransactionForm(FormControlMixin, forms.ModelForm):
    class Meta:
        model = Transaction
        fields = ["account", "category", "amount", "date", "description"]
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = Account.objects.filter(user=user)
        self.fields["category"].queryset = Category.objects.filter(user=user)


class TransactionFilterForm(FormControlMixin, forms.Form):
    """GET filters of the transaction list. Invalid values are simply not applied."""

    account = forms.ModelChoiceField(queryset=Account.objects.none(), required=False)
    category = forms.ModelChoiceField(queryset=Category.objects.none(), required=False)
    type = forms.ChoiceField(
        choices=[("", "All types")] + Category.Type.choices, required=False
    )
    date_from = forms.DateField(
        required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    date_to = forms.DateField(
        required=False, widget=forms.DateInput(attrs={"type": "date"})
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = Account.objects.filter(user=user)
        self.fields["category"].queryset = Category.objects.filter(user=user)

    def clean(self):
        cleaned = super().clean()
        date_from, date_to = cleaned.get("date_from"), cleaned.get("date_to")
        if date_from and date_to and date_from > date_to:
            self.add_error("date_to", "This date must not be before the start date.")
        return cleaned

    def apply(self, queryset):
        """Filter a Transaction queryset with the valid values only."""
        data = self.cleaned_data
        if data.get("account"):
            queryset = queryset.filter(account=data["account"])
        if data.get("category"):
            queryset = queryset.filter(category=data["category"])
        if data.get("type"):
            queryset = queryset.filter(category__type=data["type"])
        if data.get("date_from"):
            queryset = queryset.filter(date__gte=data["date_from"])
        if data.get("date_to"):
            queryset = queryset.filter(date__lte=data["date_to"])
        return queryset
class TransactionImportForm(FormControlMixin, forms.Form):
    """Account + category chosen here; the file only has date, amount, description."""

    account = forms.ModelChoiceField(queryset=Account.objects.none())
    category = forms.ModelChoiceField(queryset=Category.objects.none())
    file = forms.FileField()

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = Account.objects.filter(user=user)
        self.fields["category"].queryset = Category.objects.filter(user=user)
        self.rows, self.row_errors, self.row_errors_count = [], [], 0

    def clean_file(self):
        uploaded = self.cleaned_data["file"]
        try:
            self.rows, self.row_errors, self.row_errors_count = (
                parse_transactions_csv(uploaded)
            )
        except CSVFileError as exc:
            raise forms.ValidationError(str(exc))
        return uploaded

    def clean(self):
        cleaned = super().clean()
        if self.row_errors_count:
            n = self.row_errors_count
            raise forms.ValidationError(
                f"{n} invalid row{'s' if n > 1 else ''} found. Nothing was imported."
            )
        return cleaned