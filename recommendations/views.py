"""'Recommended for you', built like a feed: opening the page never waits for the AI.

- GET /recommendations/ shows the user's saved picks at once (or a spinner on the very first visit).
- If the profile or the jobs changed since the picks were made, the page asks
  POST /recommendations/update/ in the background; the server calls the AI, saves the new picks and
  sends back the updated list, which replaces the old one on screen.
- "Refresh picks" posts to the same address with force=1 to ask the AI again on purpose.
- Logged out, GET /recommendations/ explains what "For you" does, shows 3 real open jobs as examples and asks the
  visitor to log in or sign up (issue #129). It never calls the AI.
"""

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import render
from django.views.decorators.http import require_POST

from profiles.models import Profile

from . import ai
from .candidates import candidate_jobs, real_companies, real_open_jobs
from .models import RecommendationSet, SavedRecommendation


def profile_is_empty(profile):
    """Nothing to pick for: no sentence and no chips. Same rule as the "tell us what you're looking for" banner on Home
    and Jobs (Profile.has_search, #131), so the two never disagree. "background" and "skills" alone don't count: the
    profile page doesn't show them (#113); background is now only a summary the AI makes from the sentence."""
    return not profile.has_search


def load_inputs(user):
    """What the AI would be shown: (profile, jobs, messages), or a reason it can't run ('needs_profile'/'no_jobs').
    The jobs are the best matches for the profile's chips among the real open jobs (recommendations/candidates.py)."""
    profile = Profile.objects.filter(user=user).first()
    if profile is None or profile_is_empty(profile):
        return None, "needs_profile"
    jobs = candidate_jobs(profile, ai.MAX_JOBS_SENT)
    if not jobs:
        return None, "no_jobs"
    return (profile, jobs, ai.build_messages(profile, jobs)), None


def build_context(user, ai_error=False, inputs=None, problem=None):
    """What the page shows. `inputs`/`problem`: a load_inputs() result already made by the caller (saves a query)."""
    context = {
        "recommendations": [],
        "needs_profile": False,
        "no_jobs": False,
        "ai_error": ai_error,
        "has_picks": False,
        "picked_at": None,
        "needs_update": False,
    }
    if inputs is None and problem is None:
        inputs, problem = load_inputs(user)
    if problem:
        context[problem] = True
        return context
    _, _, messages = inputs
    saved = RecommendationSet.objects.filter(user=user).first()
    if saved is not None:
        context["has_picks"] = True
        context["picked_at"] = saved.updated_at
        # Saved picks whose job has since closed (taken off the company's careers page, issue #34) or belongs to a fake
        # demo company are not shown. Picks of deleted jobs are deleted with the job.
        picks = saved.items.filter(real_companies("job__company"), job__is_open=True).select_related("job__company")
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


EXAMPLES_SHOWN = 3
EXAMPLES_LOOKED_AT = 30  # the newest open jobs the examples are picked from (one query, no AI)


def example_jobs(count=EXAMPLES_SHOWN):
    """A few real open jobs that show logged-out visitors what picks look like: the newest ones, from different
    companies where possible. One database query; the AI is never asked."""
    newest = list(real_open_jobs()[:EXAMPLES_LOOKED_AT])  # real companies only, never the fake demo ones (#91)
    examples, companies = [], set()
    for job in newest:
        if job.company_id not in companies:
            examples.append(job)
            companies.add(job.company_id)
    # Fewer companies than examples wanted: fill up with the next newest jobs.
    examples += [job for job in newest if job not in examples]
    return examples[:count]


def recommended_for_you(request):
    """Logged in: up to 5 jobs the AI thinks fit the user's profile, each with a one-sentence reason.
    Logged out: what this page does, a few example jobs and a "log in or sign up" banner (no AI call, issue #129)."""
    if not request.user.is_authenticated:
        return render(request, "recommendations/logged_out.html", {"examples": example_jobs()})
    return render(request, "recommendations/list.html", build_context(request.user))


@login_required
@require_POST
def update_recommendations(request):
    """Ask the AI for fresh picks if the saved ones are out of date (or force=1), save them, return the list."""
    ai_error = False
    inputs, problem = load_inputs(request.user)  # loaded once, reused by build_context below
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

    context = build_context(request.user, ai_error=ai_error, inputs=inputs, problem=problem)
    if ai_error:
        context["needs_update"] = False  # show the error instead of a spinner that never ends
    if request.headers.get("X-Requested-With") == "fetch":
        return render(request, "recommendations/_results.html", context)
    return render(request, "recommendations/list.html", context)  # works without JavaScript too
