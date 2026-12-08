from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

User = get_user_model()
PASSWORD = "s3cure-pass-123"


class SignUpTests(TestCase):
    def test_signup_page_loads(self):
        response = self.client.get(reverse("signup"))
        self.assertEqual(response.status_code, 200)

    def test_signup_creates_account_and_logs_in(self):
        response = self.client.post(
            reverse("signup"),
            {"email": "New.Person@Example.com", "password1": PASSWORD, "password2": PASSWORD},
        )
        # Straight to "what are you looking for?" (#131), with a way to skip it.
        self.assertRedirects(response, reverse("profiles:edit"))
        self.assertTrue(User.objects.filter(email="new.person@example.com").exists())
        home = self.client.get(reverse("home"))
        self.assertContains(home, "You are logged in as")

    def test_after_signup_the_search_step_offers_skip_for_now(self):
        response = self.client.post(
            reverse("signup"),
            {"email": "fresh@example.com", "password1": PASSWORD, "password2": PASSWORD},
            follow=True,
        )
        self.assertContains(response, "In a sentence or two, what are you looking for?")
        self.assertContains(response, f'<a class="text-link ask-skip" href="{reverse("jobs:list")}">Skip for now</a>',
                            html=True)

    def test_signup_returns_to_the_page_you_came_from(self):
        # A logged-out Save button links to /signup/?next=/jobs/... (#71).
        page = self.client.get(reverse("signup") + "?next=/jobs/%3Frole%3Dproduct")
        self.assertContains(page, 'name="next" value="/jobs/?role=product"')
        response = self.client.post(
            reverse("signup"),
            {"email": "back@example.com", "password1": PASSWORD, "password2": PASSWORD, "next": "/jobs/?role=product"},
        )
        self.assertRedirects(response, "/jobs/?role=product", fetch_redirect_response=False)

    def test_signup_ignores_a_next_address_on_another_site(self):
        response = self.client.post(
            reverse("signup"),
            {"email": "safe@example.com", "password1": PASSWORD, "password2": PASSWORD, "next": "https://evil.example.com/"},
        )
        self.assertRedirects(response, reverse("profiles:edit"))  # the usual first step (#131), never the other site

    def test_signup_ignores_a_protocol_relative_next_address(self):
        response = self.client.get(reverse("signup") + "?next=//evil.example.com/")
        self.assertNotContains(response, "evil.example.com")
        response = self.client.post(
            reverse("signup") + "?next=//evil.example.com/",
            {"email": "safe2@example.com", "password1": PASSWORD, "password2": PASSWORD},
        )
        self.assertRedirects(response, reverse("profiles:edit"))

    def test_signup_rejects_duplicate_email(self):
        User.objects.create_user(email="taken@example.com", password=PASSWORD)
        response = self.client.post(
            reverse("signup"),
            {"email": "TAKEN@example.com", "password1": PASSWORD, "password2": PASSWORD},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already exists")
        self.assertEqual(User.objects.count(), 1)

    def test_signup_rejects_mismatched_passwords(self):
        response = self.client.post(
            reverse("signup"),
            {"email": "x@example.com", "password1": PASSWORD, "password2": "different-pass-456"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.exists())


class LoginLogoutTests(TestCase):
    def setUp(self):
        User.objects.create_user(email="member@example.com", password=PASSWORD)

    def test_login_page_loads(self):
        response = self.client.get(reverse("login"))
        self.assertEqual(response.status_code, 200)

    def test_login_with_email_and_password(self):
        response = self.client.post(reverse("login"), {"username": "member@example.com", "password": PASSWORD})
        self.assertRedirects(response, reverse("home"))
        self.assertContains(self.client.get(reverse("home")), "member@example.com")

    def test_login_email_is_case_insensitive(self):
        response = self.client.post(reverse("login"), {"username": "Member@Example.com", "password": PASSWORD})
        self.assertRedirects(response, reverse("home"))

    def test_login_fails_with_wrong_password(self):
        response = self.client.post(reverse("login"), {"username": "member@example.com", "password": "wrong"})
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(self.client.get(reverse("home")), "You are logged in as")

    def test_wrong_password_shows_our_own_wording(self):
        # #96: not Django's "both fields may be case-sensitive" (our email login isn't).
        response = self.client.post(reverse("login"), {"username": "member@example.com", "password": "wrong"})
        self.assertEqual(response.context["form"].non_field_errors(), ["That email and password don't match."])
        self.assertContains(response, "That email and password don&#x27;t match.")
        self.assertNotContains(response, "case-sensitive")

    def test_logout(self):
        self.client.login(username="member@example.com", password=PASSWORD)
        response = self.client.post(reverse("logout"))
        self.assertRedirects(response, reverse("home"))
        self.assertNotContains(self.client.get(reverse("home")), "You are logged in as")


class AuthPagesDesignTests(TestCase):
    """Issue #78: log in and sign up link to each other and keep the page you came from (review note on #82)."""

    def test_signup_links_to_login_with_next(self):
        response = self.client.get(reverse("signup") + "?next=/jobs/%3Frole%3Dproduct")
        self.assertContains(response, 'href="/login/?next=/jobs/%3Frole%3Dproduct"')
        self.assertContains(response, 'class="auth-card"')

    def test_login_links_to_signup_with_next(self):
        response = self.client.get(reverse("login") + "?next=/tracker/")
        self.assertContains(response, 'href="/signup/?next=/tracker/"')

    def test_links_have_no_next_when_there_is_none(self):
        self.assertContains(self.client.get(reverse("login")), 'href="/signup/"')
        self.assertContains(self.client.get(reverse("signup")), 'href="/login/"')
