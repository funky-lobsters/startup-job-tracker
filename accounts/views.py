from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme

from .forms import LoginForm, SignUpForm


def signup(request):
    """Show the sign-up form; on success create the account and log the user in.

    `?next=/jobs/` (e.g. from a logged-out Save button, #71) sends them back there afterwards, if it's on our own site.
    Without one, they go to "what are you looking for?" (/profile/, issue #131), which they can skip."""
    next_url = request.POST.get("next") or request.GET.get("next") or ""
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        next_url = ""
    if request.user.is_authenticated:
        return redirect("home")
    if request.method == "POST":
        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            return redirect(next_url or "profiles:edit")
    else:
        form = SignUpForm()
    return render(request, "registration/signup.html", {"form": form, "next": next_url})


class LoginView(auth_views.LoginView):
    """Django's standard log in page, using our form that limits wrong-password attempts (issue #120)."""

    form_class = LoginForm
    redirect_authenticated_user = True
