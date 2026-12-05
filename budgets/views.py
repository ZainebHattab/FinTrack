import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from .forms import BudgetForm
from .models import Alert, Budget


class OwnBudgetsMixin(LoginRequiredMixin):
    """Login required, and the queryset is always limited to request.user."""

    def get_queryset(self):
        return Budget.objects.filter(user=self.request.user).select_related(
            "category"
        )


class BudgetFormKwargsMixin:
    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs


def _shift_month(month, delta):
    index = month.year * 12 + (month.month - 1) + delta
    return datetime.date(index // 12, index % 12 + 1, 1)


class BudgetListView(OwnBudgetsMixin, ListView):
    template_name = "budgets/budget_list.html"
    context_object_name = "budgets"

    def get_month(self):
        param = self.request.GET.get("month", "")
        try:
            return datetime.datetime.strptime(param, "%Y-%m").date()
        except ValueError:
            return timezone.localdate().replace(day=1)

    def get_queryset(self):
        return super().get_queryset().filter(month=self.get_month())

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        month = self.get_month()
        context["month"] = month
        context["prev_month"] = _shift_month(month, -1).strftime("%Y-%m")
        context["next_month"] = _shift_month(month, 1).strftime("%Y-%m")
        return context


class BudgetCreateView(LoginRequiredMixin, BudgetFormKwargsMixin, CreateView):
    model = Budget
    form_class = BudgetForm
    template_name = "budgets/budget_form.html"
    success_url = reverse_lazy("budget_list")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["budget"] = None
        return context

    def form_valid(self, form):
        form.instance.user = self.request.user
        response = super().form_valid(form)
        messages.success(self.request, "Budget created.")
        return response


class BudgetUpdateView(OwnBudgetsMixin, BudgetFormKwargsMixin, UpdateView):
    form_class = BudgetForm
    template_name = "budgets/budget_form.html"
    context_object_name = "budget"
    success_url = reverse_lazy("budget_list")

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Budget updated.")
        return response


class BudgetDeleteView(OwnBudgetsMixin, DeleteView):
    template_name = "budgets/budget_confirm_delete.html"
    context_object_name = "budget"
    success_url = reverse_lazy("budget_list")

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Budget deleted.")
        return response


class AlertListView(LoginRequiredMixin, ListView):
    template_name = "budgets/alert_list.html"
    context_object_name = "alerts"

    def get_queryset(self):
        return Alert.objects.filter(
            budget__user=self.request.user
        ).select_related("budget__category")


@login_required
@require_POST
def alert_mark_read(request, pk):
    alert = get_object_or_404(Alert, pk=pk, budget__user=request.user)
    alert.is_read = True
    alert.save(update_fields=["is_read"])
    return redirect("alert_list")


@login_required
@require_POST
def alert_mark_all_read(request):
    Alert.objects.filter(budget__user=request.user, is_read=False).update(
        is_read=True
    )
    return redirect("alert_list")