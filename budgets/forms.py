from django import forms
from django.utils import timezone

from transactions.models import Category
from users.forms import FormControlMixin

from .models import Budget, GoalContribution, SavingsGoal


class BudgetForm(FormControlMixin, forms.ModelForm):
    # Browser <input type="month"> sends and shows "YYYY-MM".
    month = forms.DateField(
        input_formats=["%Y-%m"],
        widget=forms.DateInput(format="%Y-%m", attrs={"type": "month"}),
    )

    class Meta:
        model = Budget
        fields = ["category", "month", "currency", "limit_amount"]

    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.filter(
            user=user, type="expense"
        )
        if not self.instance.pk:
            self.initial["currency"] = user.profile.currency

    def clean(self):
        cleaned = super().clean()
        category = cleaned.get("category")
        month = cleaned.get("month")
        currency = cleaned.get("currency")
        if category and month and currency:
            duplicates = Budget.objects.filter(
                user=self.user,
                category=category,
                month=month.replace(day=1),
                currency=currency,
            )
            if self.instance.pk:
                duplicates = duplicates.exclude(pk=self.instance.pk)
            if duplicates.exists():
                raise forms.ValidationError(
                    "A budget already exists for this category, month and currency."
                )
        return cleaned
class SavingsGoalForm(FormControlMixin, forms.ModelForm):
    class Meta:
        model = SavingsGoal
        fields = ["name", "currency", "target_amount", "deadline"]
        widgets = {
            "deadline": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.initial["currency"] = user.profile.currency

    def clean_deadline(self):
        deadline = self.cleaned_data.get("deadline")
        # Only checked when set or changed, so an old goal can still be edited.
        if (
            deadline
            and "deadline" in self.changed_data
            and deadline < timezone.localdate()
        ):
            raise forms.ValidationError("The deadline must be today or later.")
        return deadline


class GoalContributionForm(FormControlMixin, forms.ModelForm):
    class Meta:
        model = GoalContribution
        fields = ["amount", "date"]
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }