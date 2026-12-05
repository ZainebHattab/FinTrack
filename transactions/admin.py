from django.contrib import admin

from .models import Category, Transaction


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "type", "user")
    list_filter = ("type",)
    search_fields = ("name", "user__username")


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ("date", "account", "category", "amount", "currency")
    list_filter = ("category__type", "account__currency")
    list_select_related = ("account", "category")
    search_fields = ("description", "account__name", "account__user__username")
    date_hierarchy = "date"