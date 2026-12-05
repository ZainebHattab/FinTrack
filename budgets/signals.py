import datetime

from django.core.exceptions import ObjectDoesNotExist
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from accounts.models import Account
from transactions.models import Transaction

from .models import Alert, Budget


def sync_alerts(budget, create=True):
    """Make the budget's alerts match its current spending.

    Alerts for thresholds no longer reached are deleted. Missing alerts for
    thresholds reached are created only when create=True.
    """
    reached = set(budget.reached_thresholds())
    budget.alerts.exclude(threshold__in=reached).delete()
    if create:
        for threshold in reached:
            Alert.objects.get_or_create(budget=budget, threshold=threshold)


def _budget_key(transaction):
    """What identifies the budget a transaction counts against."""
    account = transaction.account
    date = transaction.date
    if isinstance(date, str):
        date = datetime.date.fromisoformat(date)
    return (
        account.user_id,
        account.currency,
        transaction.category_id,
        date.replace(day=1),
    )


def _sync_for_key(key, create):
    user_id, currency, category_id, month = key
    budgets = Budget.objects.filter(
        user_id=user_id,
        currency=currency,
        category_id=category_id,
        month=month,
    )
    for budget in budgets:
        sync_alerts(budget, create=create)


@receiver(pre_save, sender=Transaction)
def remember_old_budget_key(sender, instance, raw=False, **kwargs):
    # An edit can change account, category or date: remember the old budget.
    instance._old_budget_key = None
    if raw or instance.pk is None:
        return
    old = (
        Transaction.objects.select_related("account")
        .filter(pk=instance.pk)
        .first()
    )
    if old:
        instance._old_budget_key = _budget_key(old)


@receiver(post_save, sender=Transaction)
def sync_on_transaction_save(sender, instance, raw=False, **kwargs):
    if raw:
        return
    key = _budget_key(instance)
    _sync_for_key(key, create=True)
    old_key = getattr(instance, "_old_budget_key", None)
    if old_key and old_key != key:
        # Spending of the old budget only went down: remove, never create.
        _sync_for_key(old_key, create=False)


@receiver(post_delete, sender=Transaction)
def sync_on_transaction_delete(sender, instance, **kwargs):
    # Deleting can only lower spending: remove alerts, never create them.
    # This keeps cascade deletes (account, user) safe.
    try:
        key = _budget_key(instance)
    except ObjectDoesNotExist:
        return
    _sync_for_key(key, create=False)


@receiver(post_save, sender=Budget)
def sync_on_budget_save(sender, instance, raw=False, **kwargs):
    # New budget over existing transactions, or limit/category/month edited.
    if not raw:
        sync_alerts(instance)


@receiver(post_save, sender=Account)
def sync_on_account_save(sender, instance, created, raw=False, **kwargs):
    # Changing an account's currency moves its transactions to other budgets.
    if raw or created:
        return
    for budget in Budget.objects.filter(user_id=instance.user_id):
        sync_alerts(budget)