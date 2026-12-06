from django.contrib import admin

from .models import Alert, Budget
from .models import Alert, Budget, GoalContribution, SavingsGoal

@admin.register(Budget)
class BudgetAdmin(admin.ModelAdmin):
    list_display = ("category", "user", "month", "currency", "limit_amount")
    list_filter = ("currency", "month")
    search_fields = ("category__name", "user__username", "user__email")


@admin.register(Alert)
class AlertAdmin(admin.ModelAdmin):
    list_display = ("budget", "threshold", "is_read", "created_at")
    list_filter = ("threshold", "is_read")

class GoalContributionInline(admin.TabularInline):
    model = GoalContribution
    extra = 0


@admin.register(SavingsGoal)
class SavingsGoalAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "currency", "target_amount", "deadline")
    list_filter = ("currency",)
    search_fields = ("name", "user__username", "user__email")
    inlines = [GoalContributionInline]