import csv
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.db.models import Q, RestrictedError, Sum
from django.http import HttpResponse, HttpResponseRedirect
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import (
    CreateView, DeleteView, FormView, ListView,TemplateView, UpdateView, View,
)

from accounts.models import Account
from budgets.models import Budget
from budgets.signals import sync_alerts
from . import dashboard

from .csvutils import IMPORT_HEADER, safe_cell
from .forms import (
    CategoryForm, TransactionFilterForm, TransactionForm, TransactionImportForm,
)
from .models import Category, Transaction


class UserFormKwargsMixin:
    """Passes request.user to forms that need it (never used on delete views)."""

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs


# ---------- Categories ----------


class OwnCategoriesMixin(LoginRequiredMixin):
    """Login required, and the queryset is always limited to request.user."""

    def get_queryset(self):
        return Category.objects.filter(user=self.request.user)


class CategoryListView(OwnCategoriesMixin, ListView):
    template_name = "transactions/category_list.html"
    context_object_name = "categories"


class CategoryCreateView(LoginRequiredMixin, UserFormKwargsMixin, CreateView):
    model = Category
    form_class = CategoryForm
    template_name = "transactions/category_form.html"
    success_url = reverse_lazy("category_list")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["category"] = None
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Category created.")
        return response


class CategoryUpdateView(OwnCategoriesMixin, UserFormKwargsMixin, UpdateView):
    form_class = CategoryForm
    template_name = "transactions/category_form.html"
    context_object_name = "category"
    success_url = reverse_lazy("category_list")

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Category updated.")
        return response


class CategoryDeleteView(OwnCategoriesMixin, DeleteView):
    template_name = "transactions/category_confirm_delete.html"
    context_object_name = "category"
    success_url = reverse_lazy("category_list")

    def form_valid(self, form):
        try:
            response = super().form_valid(form)
        except RestrictedError:
            messages.error(
                self.request,
                "This category has transactions and cannot be deleted.",
            )
            return HttpResponseRedirect(self.get_success_url())
        messages.success(self.request, "Category deleted.")
        return response


# ---------- Transactions ----------


class OwnTransactionsMixin(LoginRequiredMixin):
    """A transaction belongs to the user who owns its account."""

    def get_queryset(self):
        return Transaction.objects.filter(
            account__user=self.request.user
        ).select_related("account", "category")


class TransactionListView(OwnTransactionsMixin, ListView):
    template_name = "transactions/transaction_list.html"
    context_object_name = "transactions"
    paginate_by = 20

    def get_queryset(self):
        queryset = super().get_queryset()
        self.filter_form = TransactionFilterForm(
            self.request.GET, user=self.request.user
        )
        self.filter_form.is_valid()  # fills cleaned_data with the valid values
        return self.filter_form.apply(queryset)

    def get_totals(self):
        """Totals of ALL filtered rows (not just this page), one item per currency."""
        rows = (
            self.object_list.order_by()
            .values("account__currency")
            .annotate(
                income=Sum("amount", filter=Q(category__type=Category.Type.INCOME)),
                expense=Sum("amount", filter=Q(category__type=Category.Type.EXPENSE)),
            )
            .order_by("account__currency")
        )
        totals = []
        for row in rows:
            income = row["income"] or Decimal("0.00")
            expense = row["expense"] or Decimal("0.00")
            totals.append(
                {
                    "currency": row["account__currency"],
                    "income": income,
                    "expense": expense,
                    "net": income - expense,
                }
            )
        return totals

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        params = self.request.GET.copy()
        params.pop("page", None)
        context["filter_form"] = self.filter_form
        context["querystring"] = params.urlencode()
        context["totals"] = self.get_totals()
        return context


class TransactionCreateView(LoginRequiredMixin, UserFormKwargsMixin, CreateView):
    model = Transaction
    form_class = TransactionForm
    template_name = "transactions/transaction_form.html"
    success_url = reverse_lazy("transaction_list")

    def get_initial(self):
        initial = super().get_initial()
        requested = self.request.GET.get("account", "")
        own_ids = {
            str(pk)
            for pk in Account.objects.filter(user=self.request.user).values_list(
                "pk", flat=True
            )
        }
        if requested in own_ids:
            initial["account"] = requested
        return initial

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["transaction"] = None
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Transaction created.")
        return response


class TransactionUpdateView(OwnTransactionsMixin, UserFormKwargsMixin, UpdateView):
    form_class = TransactionForm
    template_name = "transactions/transaction_form.html"
    context_object_name = "transaction"
    success_url = reverse_lazy("transaction_list")

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Transaction updated.")
        return response


class TransactionDeleteView(OwnTransactionsMixin, DeleteView):
    template_name = "transactions/transaction_confirm_delete.html"
    context_object_name = "transaction"
    success_url = reverse_lazy("transaction_list")

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Transaction deleted.")
        return response

# ---------- CSV export ----------


class TransactionExportView(OwnTransactionsMixin, View):
    """All rows matching the list filters (same GET params, no pagination)."""

    header = [
        "date", "account", "category", "type", "amount", "currency", "description",
    ]

    def get(self, request, *args, **kwargs):
        form = TransactionFilterForm(request.GET, user=request.user)
        form.is_valid()  # invalid values are simply not applied
        queryset = form.apply(self.get_queryset())

        filename = f"fintrack-transactions-{timezone.localdate():%Y-%m-%d}.csv"
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response.write("\ufeff")  # BOM so Excel reads UTF-8 correctly

        writer = csv.writer(response)
        writer.writerow(self.header)
        for t in queryset.iterator():
            writer.writerow(
                [
                    t.date.isoformat(),
                    safe_cell(t.account.name),
                    safe_cell(t.category.name),
                    t.category.type,
                    f"{t.amount:.2f}",
                    t.account.currency,
                    safe_cell(t.description),
                ]
            )
        return response
# ---------- CSV import ----------


class TransactionImportView(LoginRequiredMixin, UserFormKwargsMixin, FormView):
    form_class = TransactionImportForm
    template_name = "transactions/transaction_import.html"
    success_url = reverse_lazy("transaction_list")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        form = context["form"]
        context["row_errors"] = getattr(form, "row_errors", [])
        context["row_errors_count"] = getattr(form, "row_errors_count", 0)
        return context

    def form_valid(self, form):
        account = form.cleaned_data["account"]
        category = form.cleaned_data["category"]
        new_transactions = [
            Transaction(account=account, category=category, **row)
            for row in form.rows
        ]
        months = {row["date"].replace(day=1) for row in form.rows}

        with transaction.atomic():
            Transaction.objects.bulk_create(new_transactions)
            # bulk_create fires no signals: sync the affected budgets once each.
            budgets = Budget.objects.filter(
                user=self.request.user,
                currency=account.currency,
                category=category,
                month__in=months,
            )
            for budget in budgets:
                sync_alerts(budget)

        count = len(new_transactions)
        messages.success(
            self.request,
            f"{count} transaction{'s' if count != 1 else ''} imported.",
        )
        return super().form_valid(form)


class TransactionImportTemplateView(LoginRequiredMixin, View):
    def get(self, request, *args, **kwargs):
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = (
            'attachment; filename="fintrack-import-template.csv"'
        )
        response.write("\ufeff")
        writer = csv.writer(response)
        writer.writerow(IMPORT_HEADER)
        writer.writerow([f"{timezone.localdate():%Y-%m-%d}", "12.50", "Example"])
        return response

# ---------- Dashboard ----------


class DashboardView(LoginRequiredMixin, TemplateView):
    """GET only (TemplateView has no post). Optional ?currency=&month=YYYY-MM."""

    template_name = "transactions/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            dashboard.build_context(
                self.request.user,
                self.request.GET.get("currency"),
                self.request.GET.get("month"),
            )
        )
        return context