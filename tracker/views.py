from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.html import format_html
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from jobs.models import Job

from .models import SavedJob


def back_to(request, default):
    """Where to go after a button press: the page the form came from, if it's on our own site."""
    target = request.POST.get("next", "")
    if url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(target)
    return redirect(default)


# What each column means, for the logged-out explainer (issue #129).
STATUS_EXPLAINED = [
    (SavedJob.Status.SAVED, "Jobs you bookmarked with the Save button while browsing."),
    (SavedJob.Status.APPLIED, "You sent your application. Now you know who to follow up with."),
    (SavedJob.Status.INTERVIEWING, "You're talking to the team. Keep every process in one place."),
    (SavedJob.Status.OFFER, "You got an offer. Congratulations!"),
]


def tracker(request):
    """My saved jobs as a Notion-style board: one column per status, most recently saved first.
    Only ever the logged-in user's own. Logged out: what this page is for and a sign-up banner (issue #129)."""
    if not request.user.is_authenticated:
        return render(request, "tracker/logged_out.html", {
            "steps": [(status.value, status.label, text) for status, text in STATUS_EXPLAINED],
        })
    saved_jobs = list(SavedJob.objects.filter(user=request.user).select_related("job__company"))
    columns = [
        (value, label, [saved for saved in saved_jobs if saved.status == value])
        for value, label in SavedJob.Status.choices
    ]
    return render(request, "tracker/list.html", {
        "saved_jobs": saved_jobs,
        "columns": columns,
        "status_choices": SavedJob.Status.choices,
        "saved_jobs_total": len(saved_jobs),  # for the menu badge, so it needs no extra query here
    })


@login_required
@require_POST
def save_job(request, job_id):
    """Save a job to my tracker. Saving it again changes nothing (no duplicates)."""
    job = get_object_or_404(Job, pk=job_id)
    _, created = SavedJob.objects.get_or_create(user=request.user, job=job)
    if created:
        # format_html escapes the job title; only our own link is real HTML. The message stays "safe" through the
        # redirect (Django's message storage remembers that), so the page shows the link as a link.
        messages.success(request, format_html(
            'Saved “{}”. <a href="{}">View your saved jobs</a>', job.title, reverse("tracker:list"),
        ))
    return back_to(request, "jobs:list")


@login_required
@require_POST
def change_status(request, pk):
    """Change the status of one of MY saved jobs (moving its card to another column).
    Someone else's saved job is "not found". The board's drag-and-drop asks for JSON
    (Accept: application/json) and gets a short answer instead of a page reload."""
    saved = get_object_or_404(SavedJob, pk=pk, user=request.user)
    status = request.POST.get("status", "")
    wants_json = "application/json" in request.headers.get("Accept", "")
    if wants_json:
        if status not in SavedJob.Status.values:
            return JsonResponse({"error": "unknown status"}, status=400)
        saved.status = status
        saved.save(update_fields=["status", "updated_at"])
        return JsonResponse({"id": saved.pk, "status": saved.status})
    if status in SavedJob.Status.values:
        saved.status = status
        saved.save(update_fields=["status", "updated_at"])
        messages.success(request, f"“{saved.job.title}” is now {saved.get_status_display()}.")
    else:
        messages.error(request, "Please pick one of the listed statuses.")
    return redirect("tracker:list")


@login_required
@require_POST
def remove(request, pk):
    """Remove one of MY saved jobs from the tracker. Someone else's saved job is "not found"."""
    saved = get_object_or_404(SavedJob, pk=pk, user=request.user)
    title = saved.job.title
    saved.delete()
    messages.success(request, f"Removed “{title}” from your saved jobs.")
    return redirect("tracker:list")
