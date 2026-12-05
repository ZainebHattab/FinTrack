from .models import Alert


def alerts(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"unread_alerts_count": 0}
    return {
        "unread_alerts_count": Alert.objects.filter(
            budget__user=user, is_read=False
        ).count()
    }