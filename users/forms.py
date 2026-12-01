from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.db import transaction

from .models import Profile, User


class FormControlMixin:
    """Adds the Bootstrap class to every input (form-select for selects)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            existing = field.widget.attrs.get("class", "")
            field.widget.attrs["class"] = f"{existing} {css}".strip()


class RegisterForm(FormControlMixin, UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")


class ProfileForm(FormControlMixin, forms.ModelForm):
    currency = forms.ChoiceField(choices=Profile.Currency.choices)
    monthly_income = forms.DecimalField(
        required=False, min_value=0, max_digits=10, decimal_places=2
    )

    class Meta:
        model = User
        fields = ("first_name", "last_name", "email")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        profile = self.instance.profile
        self.initial["currency"] = profile.currency
        self.initial["monthly_income"] = profile.monthly_income

    def save(self, commit=True):
        user = super().save(commit=False)
        profile = user.profile
        profile.currency = self.cleaned_data["currency"]
        profile.monthly_income = self.cleaned_data["monthly_income"]
        if commit:
            with transaction.atomic():
                user.save()
                profile.save()
        return user