from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.template.loader import render_to_string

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

# How each group is shown on the page (templates/profiles/_toggle_group.html). Free-text groups also have a limit,
# a maximum length, a label and example text for their text box, and a word for the "up to 5 cities" message.
GROUPS = {
    "role": {"label": "Role"},
    "industry": {"label": "Industry"},
    "stage": {"label": "Stage"},
    "location": {"label": "City", "limit": MAX_LOCATIONS, "maxlength": 40, "noun": "cities",
                 "input_label": "Add a city or “Remote”", "placeholder": "e.g. Boston or Remote"},
    "keyword": {"label": "Keywords", "limit": MAX_KEYWORDS, "maxlength": 30, "noun": "keywords",
                "input_label": "Add a keyword", "placeholder": "e.g. equity, B2B"},
}


def _locations(profile):
    return profile.location_list()


def _set_locations(profile, places):
    profile.preferred_locations = ", ".join(places)[:300]


def _chosen(profile, kind):
    """The values picked for one kind, in their saved order."""
    if kind == "location":
        return _locations(profile)
    return list(getattr(profile, KINDS[kind][0]) or [])


def _group(profile, kind):
    """Everything the page needs to draw one group: every option with whether it is picked, or the typed values."""
    choices = KINDS[kind][1]
    chosen = _chosen(profile, kind)
    group = {"kind": kind, **GROUPS[kind]}
    if choices is not None:
        group["options"] = [(key, label, key in chosen) for key, label in choices]
    else:
        group["values"] = chosen
        group["full"] = len(chosen) >= group["limit"]
    return group


@login_required
def edit_profile(request):
    """"What are you looking for?": one or two sentences, read by the AI, shown back as chips you can adjust.

    The page always loads the logged-in person's own profile (no id in the address), so nobody else's can be seen.
    POST actions: understand (read the sentence), remove / add (one chip), restart (write the sentence again).
    Remove / add sent by the page's small script ("Accept: application/json") get a short JSON answer instead of a
    reload: whether anything changed, a sentence for screen readers ("Added Fintech") and the group's new HTML.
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
            kind, value = request.POST.get("kind", ""), request.POST.get("value", "")
            changed = change_chip(profile, action, kind, value)
            if changed:
                _save_one_kind(profile, kind)
            message = _change_message(profile, action, kind, value, changed)
            if "application/json" in request.headers.get("Accept", ""):
                if kind not in KINDS:
                    return JsonResponse({"error": "unknown kind"}, status=400)
                html = render_to_string("profiles/_toggle_group.html", {"group": _group(profile, kind)}, request=request)
                return JsonResponse({"changed": changed, "message": message, "html": html})
            if message and not changed:
                messages.info(request, message)  # e.g. "You can add up to 5 cities" (no script: shown after reload)
        elif action == "restart":
            return redirect(f"{request.path}?edit=1")
        return redirect("profiles:edit")

    asking = not profile.about or request.GET.get("edit") == "1"
    return render(request, "profiles/edit.html", {
        "profile": profile,
        "asking": asking,
        "groups": [_group(profile, kind) for kind in KINDS],
        "ai_ready": bool(settings.OPENROUTER_API_KEY),
    })


def _save_one_kind(profile, kind):
    """Save only the field that changed. Two taps on different groups can be on their way at the same time (Render runs
    2 workers); saving the whole profile would let the second one write back the first one's old value."""
    if profile.pk is None:
        profile.save()  # first change ever: the profile doesn't exist yet
    else:
        profile.save(update_fields=[KINDS[kind][0], "updated_at"])


def _change_message(profile, action, kind, value, changed):
    """A short sentence about what just happened ("Added Fintech", "Removed Seed"), read out to screen readers."""
    if kind not in KINDS:
        return ""
    choices = KINDS[kind][1]
    group = GROUPS[kind]
    label = dict(choices).get(value, value) if choices else " ".join(value.split())[:group["maxlength"]]
    if changed:
        message = f"{'Added' if action == 'add' else 'Removed'} {label}"
        if action == "add" and "limit" in group and len(_chosen(profile, kind)) >= group["limit"]:
            message += ". That’s the most we keep. Remove one to add another."  # the text box disappears now
        return message
    chosen = _chosen(profile, kind)
    already = value in chosen if choices else label.lower() in (v.lower() for v in chosen)
    if action == "add" and already:
        return f"{label} is already in your search"
    if action == "add" and "limit" in group and len(chosen) >= group["limit"]:
        return f"You can add up to {group['limit']} {group['noun']}. Remove one to add another."
    return ""


def change_chip(profile, action, kind, value):
    """Remove or add one preference. Unknown kinds or values are ignored. Returns True if anything changed."""
    if kind not in KINDS:
        return False
    field, choices = KINDS[kind]
    value = " ".join(value.split())[:40]
    if not value:
        return False
    if kind == "location":
        before = _locations(profile)
        places = list(before)
        if action == "remove":
            places = [p for p in places if p.lower() != value.lower()]
        elif value.lower() not in (p.lower() for p in places) and len(places) < MAX_LOCATIONS:
            places.append(value)
        _set_locations(profile, places)
        return _locations(profile) != before
    before = list(getattr(profile, field) or [])
    current = list(before)
    if action == "remove":
        current = [v for v in current if v != value]
    elif choices is not None:
        if value in dict(choices) and value not in current:
            current = [key for key, _ in choices if key in current + [value]]  # keep menu order
    elif value.lower() not in (v.lower() for v in current) and len(current) < MAX_KEYWORDS:
        current.append(value[:30])
    setattr(profile, field, current)
    return current != before
