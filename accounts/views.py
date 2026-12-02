from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.urls import reverse_lazy
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from .forms import AccountForm
from .models import Account


class OwnAccountsMixin(LoginRequiredMixin):
    """Login required, and the queryset is always limited to request.user."""

    def get_queryset(self):
        return Account.objects.filter(user=self.request.user)


class AccountListView(OwnAccountsMixin, ListView):
    template_name = "accounts/account_list.html"
    context_object_name = "accounts"


class AccountCreateView(LoginRequiredMixin, CreateView):
    model = Account
    form_class = AccountForm
    template_name = "accounts/account_form.html"
    success_url = reverse_lazy("account_list")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["account"] = None
        return context

    def form_valid(self, form):
        form.instance.user = self.request.user
        response = super().form_valid(form)
        messages.success(self.request, "Account created.")
        return response


class AccountUpdateView(OwnAccountsMixin, UpdateView):
    form_class = AccountForm
    template_name = "accounts/account_form.html"
    context_object_name = "account"
    success_url = reverse_lazy("account_list")

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Account updated.")
        return response


class AccountDeleteView(OwnAccountsMixin, DeleteView):
    template_name = "accounts/account_confirm_delete.html"
    context_object_name = "account"
    success_url = reverse_lazy("account_list")

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Account deleted.")
        return response