from django import forms
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import AuthenticationForm, BaseUserCreationForm

from . import login_limit
from .models import User


class SignUpForm(BaseUserCreationForm):
    class Meta:
        model = User
        fields = ("email",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # One short hint instead of Django's four default rules (Dec 11 UX check). The rules still apply: a password
        # that breaks one gets a clear error message under the field.
        self.fields["password1"].help_text = "At least 8 characters, not a common password."
        self.fields["password2"].label = "Confirm password"
        self.fields["password2"].help_text = ""

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email


class LoginLimitMixin:
    """Refuse log in after too many wrong passwords (issue #120). See accounts/login_limit.py.

    The lock is checked BEFORE the password, so once locked even the right password is refused until the wait is over.
    """

    def clean(self):
        email = login_limit.counter_key(self.cleaned_data.get("username"))
        ip = login_limit.client_ip(self.request)
        if login_limit.is_locked(email, ip):
            raise forms.ValidationError(login_limit.LOCKED_MESSAGE, code="too_many_attempts")
        try:
            cleaned_data = super().clean()
        except forms.ValidationError:
            # Count it only when the email/password pair itself was wrong (no user found). A right password that is
            # then refused for another reason (e.g. a non-staff account at /admin/) isn't a guess. An empty form isn't counted.
            if email and self.get_user() is None:
                login_limit.record_failure(email, ip)
            raise
        if self.get_user() is not None:
            login_limit.reset(email)
        return cleaned_data


class LoginForm(LoginLimitMixin, AuthenticationForm):
    """The /login/ form: Django's standard one plus the wrong-password limit."""

    # Our own wording (#96): Django's says "both fields may be case-sensitive", but our email login isn't.
    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "That email and password don't match.",
    }


class AdminLoginForm(LoginLimitMixin, AdminAuthenticationForm):
    """The /admin/ log in form, with the same limit (so the admin page isn't a way around it)."""
