"""'Recommended for you', built like a feed: opening the page never waits for the AI.

- GET /recommendations/ shows the user's saved picks at once (or a spinner on the very first visit).
- If the profile or the jobs changed since the picks were made, the page asks
  POST /recommendations/update/ in the background; the server calls the AI, saves the new picks and
  sends back the updated list, which replaces the old one on screen.
- "Refresh picks" posts to the same address with force=1 to ask the AI again on purpose.
"""

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import render
from django.views.decorators.http import require_POST

from jobs.models import Job
from profiles.models import Profile

from . import ai
from .models import RecommendationSet, SavedRecommendation


def profile_is_empty(profile):
    return not any(
        [
            profile.background.strip(),
            profile.skills.strip(),
            profile.preferred_role_types,
            profile.preferred_locations.strip(),
            profile.preferred_stages,
            profile.about.strip(),
            profile.preferred_industries,
            profile.keywords,
        ]
    )


def load_inputs(user):
    """What the AI would be shown: (profile, jobs, messages), or a reason it can't run ('needs_profile'/'no_jobs')."""
    profile = Profile.objects.filter(user=user).first()
    if profile is None or profile_is_empty(profile):
        return None, "needs_profile"
    jobs = list(Job.objects.open().select_related("company")[: ai.MAX_JOBS_SENT])
    if not jobs:
        return None, "no_jobs"
    return (profile, jobs, ai.build_messages(profile, jobs)), None


def build_context(user, ai_error=False):
    context = {
        "recommendations": [],
        "needs_profile": False,
        "no_jobs": False,
        "ai_error": ai_error,
        "has_picks": False,
        "picked_at": None,
        "needs_update": False,
    }
    inputs, problem = load_inputs(user)
    if problem:
        context[problem] = True
        return context
    _, _, messages = inputs
    saved = RecommendationSet.objects.filter(user=user).first()
    if saved is not None:
        context["has_picks"] = True
        context["picked_at"] = saved.updated_at
        # Saved picks whose job has since closed (taken off the company's careers page, issue #34) are not shown.
        picks = saved.items.filter(job__is_open=True).select_related("job__company")
        context["recommendations"] = [(item.job, item.reason) for item in picks]
    context["needs_update"] = saved is None or saved.fingerprint != ai.fingerprint(messages)
    return context


def save_picks(user, fingerprint, picks):
    with transaction.atomic():
        saved, _ = RecommendationSet.objects.update_or_create(user=user, defaults={"fingerprint": fingerprint})
        saved.items.all().delete()
        SavedRecommendation.objects.bulk_create(
            SavedRecommendation(recommendation_set=saved, job=job, reason=reason, rank=rank)
            for rank, (job, reason) in enumerate(picks)
        )


@login_required
def recommended_for_you(request):
    """Up to 5 jobs the AI thinks fit the logged-in user's profile, each with a one-sentence reason."""
    return render(request, "recommendations/list.html", build_context(request.user))


@login_required
@require_POST
def update_recommendations(request):
    """Ask the AI for fresh picks if the saved ones are out of date (or force=1), save them, return the list."""
    ai_error = False
    inputs, problem = load_inputs(request.user)
    if not problem:
        _, jobs, messages = inputs
        current = ai.fingerprint(messages)
        saved = RecommendationSet.objects.filter(user=request.user).first()
        if request.POST.get("force") == "1" or saved is None or saved.fingerprint != current:
            try:
                picks = ai.parse_recommendations(ai.call_openrouter(messages), jobs)
                save_picks(request.user, current, picks)
            except ai.AIError:
                ai_error = True

    context = build_context(request.user, ai_error=ai_error)
    if ai_error:
        context["needs_update"] = False  # show the error instead of a spinner that never ends
    if request.headers.get("X-Requested-With") == "fetch":
        return render(request, "recommendations/_results.html", context)
    return render(request, "recommendations/list.html", context)  # works without JavaScript too
