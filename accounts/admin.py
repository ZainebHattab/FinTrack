from django.contrib import admin

from .models import Account


@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "type", "currency", "initial_balance")
    list_filter = ("type", "currency")
    search_fields = ("name", "user__username", "user__email")