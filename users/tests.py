import copy
import re

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

User = get_user_model()

PASSWORD = "Zx9!kqLm42"
NEW_PASSWORD = "Nw7#pTr85Qx"

MESSAGES = "{% for m in messages %}{{ m.message }}{% endfor %}"
PLACEHOLDER_TEMPLATES = {
    "users/register.html": MESSAGES + "{{ form.as_p }}",
    "users/login.html": MESSAGES + "{{ form.as_p }}",
    "users/profile.html": MESSAGES + "{{ form.as_p }}",
    "users/password_reset_form.html": "{{ form.as_p }}",
    "users/password_reset_done.html": "done",
    "users/password_reset_confirm.html": "{% if validlink %}{{ form.as_p }}{% else %}invalid{% endif %}",
    "users/password_reset_complete.html": "complete",
    "users/password_reset_email.html": "{{ protocol }}://{{ domain }}{% url 'password_reset_confirm' uidb64=uid token=token %}",
    "users/password_reset_subject.txt": "Reset your password",
}


def placeholder_templates():
    config = copy.deepcopy(settings.TEMPLATES[0])
    config["DIRS"] = []
    config["APP_DIRS"] = False
    config["OPTIONS"]["loaders"] = [
        ("django.template.loaders.locmem.Loader", PLACEHOLDER_TEMPLATES)
    ]
    return [config]


@override_settings(TEMPLATES=placeholder_templates())
class AuthTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "zaineb", "zaineb@example.com", PASSWORD
        )


class ProfileSignalTests(AuthTestCase):
    def test_profile_created_with_user(self):
        self.assertEqual(self.user.profile.currency, "TND")
        self.assertIsNone(self.user.profile.monthly_income)


class RegisterTests(AuthTestCase):
    data = {
        "username": "chaima",
        "email": "chaima@example.com",
        "password1": PASSWORD,
        "password2": PASSWORD,
    }

    def test_page_loads(self):
        self.assertEqual(self.client.get(reverse("register")).status_code, 200)

    def test_register_creates_user_and_profile(self):
        response = self.client.post(reverse("register"), self.data, follow=True)
        self.assertRedirects(response, reverse("login"))
        self.assertContains(response, "Account created")
        user = User.objects.get(username="chaima")
        self.assertEqual(user.profile.currency, "TND")

    def test_duplicate_email_rejected(self):
        data = {**self.data, "email": "zaineb@example.com"}
        response = self.client.post(reverse("register"), data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username="chaima").exists())

    def test_password_mismatch_rejected(self):
        data = {**self.data, "password2": "different-Pass1!"}
        response = self.client.post(reverse("register"), data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username="chaima").exists())


class LoginLogoutTests(AuthTestCase):
    def test_login_redirects_to_profile(self):
        response = self.client.post(
            reverse("login"), {"username": "zaineb", "password": PASSWORD}
        )
        self.assertRedirects(response, reverse("profile"))
        self.assertIn("_auth_user_id", self.client.session)

    def test_wrong_password_rejected(self):
        response = self.client.post(
            reverse("login"), {"username": "zaineb", "password": "wrong"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_logout_via_post(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("logout"))
        self.assertRedirects(response, reverse("login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_logout_via_get_refused(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("logout"))
        self.assertEqual(response.status_code, 405)
        self.assertIn("_auth_user_id", self.client.session)


class PasswordResetTests(AuthTestCase):
    def test_full_flow(self):
        response = self.client.post(
            reverse("password_reset"), {"email": "zaineb@example.com"}
        )
        self.assertRedirects(response, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)

        link = re.search(r"https?://\S+", mail.outbox[0].body).group(0)
        response = self.client.get(link, follow=True)
        self.assertTrue(response.context["validlink"])
        set_password_url = response.redirect_chain[-1][0]

        response = self.client.post(
            set_password_url,
            {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD},
        )
        self.assertRedirects(response, reverse("password_reset_complete"))

        self.assertTrue(self.client.login(username="zaineb", password=NEW_PASSWORD))
        self.client.logout()
        self.assertFalse(self.client.login(username="zaineb", password=PASSWORD))

    def test_unknown_email_sends_nothing(self):
        response = self.client.post(
            reverse("password_reset"), {"email": "nobody@example.com"}
        )
        self.assertRedirects(response, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), 0)

    def test_invalid_link(self):
        response = self.client.get(
            reverse("password_reset_confirm", kwargs={"uidb64": "abc", "token": "x-y"}),
            follow=True,
        )
        self.assertFalse(response.context["validlink"])


class ProfileTests(AuthTestCase):
    def setUp(self):
        super().setUp()
        self.other = User.objects.create_user(
            "chaima", "chaima@example.com", PASSWORD
        )

    def test_requires_login(self):
        response = self.client.get(reverse("profile"))
        self.assertRedirects(
            response, f"{reverse('login')}?next={reverse('profile')}"
        )

    def test_shows_own_data(self):
        self.user.profile.currency = "EUR"
        self.user.profile.save()
        self.client.force_login(self.user)
        response = self.client.get(reverse("profile"))
        form = response.context["form"]
        self.assertEqual(form.instance, self.user)
        self.assertEqual(form.initial["currency"], "EUR")
        self.assertContains(response, "zaineb@example.com")
        self.assertNotContains(response, "chaima@example.com")

    def test_edit_updates_user_and_profile(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("profile"),
            {
                "first_name": "Zaineb",
                "last_name": "Test",
                "email": "new@example.com",
                "currency": "USD",
                "monthly_income": "450.50",
            },
            follow=True,
        )
        self.assertRedirects(response, reverse("profile"))
        self.assertContains(response, "Profile updated.")
        self.user.refresh_from_db()
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.first_name, "Zaineb")
        self.assertEqual(self.user.email, "new@example.com")
        self.assertEqual(self.user.profile.currency, "USD")
        self.assertEqual(str(self.user.profile.monthly_income), "450.50")

    def test_user_edits_only_own_profile(self):
        self.client.force_login(self.user)
        self.client.post(
            reverse("profile"),
            {
                "email": "zaineb@example.com",
                "currency": "EUR",
                "monthly_income": "100",
                "user": self.other.pk,
                "id": self.other.pk,
            },
        )
        self.other.refresh_from_db()
        self.other.profile.refresh_from_db()
        self.assertEqual(self.other.profile.currency, "TND")
        self.assertIsNone(self.other.profile.monthly_income)
        self.assertEqual(self.other.email, "chaima@example.com")

    def test_invalid_data_not_saved(self):
        self.client.force_login(self.user)
        for data in (
            {"email": "", "currency": "TND"},
            {"email": "zaineb@example.com", "currency": "XXX"},
            {"email": "zaineb@example.com", "currency": "TND", "monthly_income": "-5"},
            {"email": "chaima@example.com", "currency": "TND"},  # taken by another user
        ):
            response = self.client.post(reverse("profile"), data)
            self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "zaineb@example.com")