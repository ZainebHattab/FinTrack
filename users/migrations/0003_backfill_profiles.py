from django.db import migrations


def create_profiles(apps, schema_editor):
    User = apps.get_model("users", "User")
    Profile = apps.get_model("users", "Profile")
    for user in User.objects.filter(profile__isnull=True):
        Profile.objects.create(user=user)


class Migration(migrations.Migration):

    dependencies = [
        ("users", "0002_profile"),  # keep what Django generated here
    ]

    operations = [
        migrations.RunPython(create_profiles, migrations.RunPython.noop),
    ]