from django.db import migrations

from transactions.defaults import DEFAULT_CATEGORIES


def create_default_categories(apps, schema_editor):
    User = apps.get_model("users", "User")
    Category = apps.get_model("transactions", "Category")
    Category.objects.bulk_create(
        [
            Category(user=user, name=name, type=type_)
            for user in User.objects.all()
            for type_, names in DEFAULT_CATEGORIES.items()
            for name in names
        ],
        ignore_conflicts=True,
    )


class Migration(migrations.Migration):

    dependencies = [
        ("transactions", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(create_default_categories, migrations.RunPython.noop),
    ]