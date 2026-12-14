from django import forms

from users.forms import FormControlMixin

from .models import Account


class AccountForm(FormControlMixin, forms.ModelForm):
    class Meta:
        model = Account
        fields = ["name", "type", "currency", "initial_balance"]
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk and self.instance.transactions.exists():
            currency = self.fields["currency"]
            currency.disabled = True
            currency.help_text = "Locked: this account already has transactions."