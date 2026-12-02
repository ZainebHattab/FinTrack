from django import forms

from users.forms import FormControlMixin

from .models import Account


class AccountForm(FormControlMixin, forms.ModelForm):
    class Meta:
        model = Account
        fields = ["name", "type", "currency", "initial_balance"]