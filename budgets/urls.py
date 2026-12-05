from django.urls import path

from . import views

urlpatterns = [
    path("", views.BudgetListView.as_view(), name="budget_list"),
    path("new/", views.BudgetCreateView.as_view(), name="budget_create"),
    path("<int:pk>/edit/", views.BudgetUpdateView.as_view(), name="budget_update"),
    path("<int:pk>/delete/", views.BudgetDeleteView.as_view(), name="budget_delete"),
    path("alerts/", views.AlertListView.as_view(), name="alert_list"),
    path("alerts/read-all/", views.alert_mark_all_read, name="alert_mark_all_read"),
    path("alerts/<int:pk>/read/", views.alert_mark_read, name="alert_mark_read"),
]