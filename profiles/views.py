from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from jobs.models import Company
from recommendations.ai import AIError

from .models import ROLE_TYPE_CHOICES, STAGE_CHOICES, Profile
from .understand import MAX_KEYWORDS, MAX_LOCATIONS, understand

# Chip kinds: kind -> (profile field, allowed choices or None for free text)
KINDS = {
    "role": ("preferred_role_types", ROLE_TYPE_CHOICES),
    "industry": ("preferred_industries", list(Company.Industry.choices)),
    "stage": ("preferred_stages", STAGE_CHOICES),
    "location": ("preferred_locations", None),
    "keyword": ("keywords", None),
}


def _locations(profile):
    return profile.location_list()


def _set_locations(profile, places):
    profile.preferred_locations = ", ".join(places)[:300]


@login_required
def edit_profile(request):
    """"What are you looking for?": one or two sentences, read by the AI, shown back as chips you can adjust.

    The page always loads the logged-in person's own profile (no id in the address), so nobody else's can be seen.
    POST actions: understand (read the sentence), remove / add (one chip), restart (write the sentence again).
    """
    profile = Profile.objects.filter(user=request.user).first() or Profile(user=request.user)

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "understand":
            about = " ".join(request.POST.get("about", "").split())
            if len(about) < 10:
                messages.error(request, "Tell us a little more: a sentence or two is perfect.")
            else:
                try:
                    understand(profile, about)
                    messages.success(request, "Got it. Your job board is now personalised.")
                except AIError:
                    messages.error(request, "We saved your answer but couldn't read it right now. "
                                            "Pick what fits below, or try again in a minute.")
        elif action in ("remove", "add"):
            change_chip(profile, action, request.POST.get("kind", ""), request.POST.get("value", ""))
            profile.save()
        elif action == "restart":
            return redirect(f"{request.path}?edit=1")
        return redirect("profiles:edit")

    asking = not profile.about or request.GET.get("edit") == "1"
    chips = []
    for kind, (field, choices) in KINDS.items():
        if choices is None:
            values = _locations(profile) if kind == "location" else profile.keywords
            chips += [(kind, value, value) for value in values]
        else:
            labels = dict(choices)
            chips += [(kind, key, labels[key]) for key in getattr(profile, field) if key in labels]
    addable = {
        kind: [(key, label) for key, label in choices if key not in getattr(profile, field)]
        for kind, (field, choices) in KINDS.items() if choices is not None
    }
    return render(request, "profiles/edit.html", {
        "profile": profile,
        "asking": asking,
        "chips": chips,
        "addable": addable,
        "ai_ready": bool(settings.OPENROUTER_API_KEY),
    })


def change_chip(profile, action, kind, value):
    """Remove or add one preference. Unknown kinds or values are ignored."""
    if kind not in KINDS:
        return
    field, choices = KINDS[kind]
    value = " ".join(value.split())[:40]
    if not value:
        return
    if kind == "location":
        places = _locations(profile)
        if action == "remove":
            places = [p for p in places if p.lower() != value.lower()]
        elif value.lower() not in (p.lower() for p in places) and len(places) < MAX_LOCATIONS:
            places.append(value)
        _set_locations(profile, places)
        return
    current = list(getattr(profile, field) or [])
    if action == "remove":
        current = [v for v in current if v != value]
    elif choices is not None:
        if value in dict(choices) and value not in current:
            current = [key for key, _ in choices if key in current + [value]]  # keep menu order
    elif value.lower() not in (v.lower() for v in current) and len(current) < MAX_KEYWORDS:
        current.append(value[:30])
    setattr(profile, field, current)
