from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from .forms import ProfileForm
from .models import Profile


@login_required
def edit_profile(request):
    """Show and save the logged-in user's own profile.

    There is no profile id in the URL: the page always loads request.user's profile, so nobody
    can open or change someone else's.
    """
    profile = Profile.objects.filter(user=request.user).first() or Profile(user=request.user)
    if request.method == "POST":
        form = ProfileForm(request.POST, instance=profile)
        if form.is_valid():
            form.save()
            messages.success(request, "Profile saved")
            return redirect("profiles:edit")
    else:
        form = ProfileForm(instance=profile)
    # The banner's progress line: how many of the 5 parts are filled in (the saved profile, not unsaved typing).
    parts = [profile.background, profile.skills, profile.preferred_role_types, profile.preferred_locations,
             profile.preferred_stages]
    skills = [s.strip() for s in (profile.skills or "").replace("\n", ",").split(",") if s.strip()]
    return render(request, "profiles/edit.html", {
        "form": form,
        "filled": sum(1 for part in parts if part),
        "skills_list": skills[:12],
    })
