from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from .defaults import DEFAULT_CATEGORIES
from .models import Category


def create_default_categories(user):
    Category.objects.bulk_create(
        [
            Category(user=user, name=name, type=type_)
            for type_, names in DEFAULT_CATEGORIES.items()
            for name in names
        ],
        ignore_conflicts=True,
    )


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def add_default_categories(sender, instance, created, **kwargs):
    if created:
        create_default_categories(instance)