from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

urlpatterns = [
    path('admin/', admin.site.urls),
    path("", RedirectView.as_view(pattern_name="account_list", permanent=False), name="home"),
    path("users/", include("users.urls")),
    path("accounts/", include("accounts.urls")),
    path("", include("transactions.urls")),
    path("budgets/", include("budgets.urls")),
    path("goals/", include("budgets.goal_urls")),
]