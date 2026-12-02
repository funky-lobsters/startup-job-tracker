from django.db.models import Case, Count, Q, When
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from recommendations.ai import AIError

from tracker.models import SavedJob

from . import glance as at_a_glance
from .matching import GOOD_MATCH, match, rank
from .models import Company, Job


def search_profile(user):
    """The logged-in person's profile if it has preferences to match jobs against (AI-personalised board), else None."""
    if not user.is_authenticated:
        return None
    from profiles.models import Profile

    profile = Profile.objects.filter(user=user).first()
    return profile if profile is not None and profile.is_personalised else None


def saved_job_ids(user):
    """Ids of the jobs this user saved (none for logged-out visitors), so their button says "Saved"."""
    if not user.is_authenticated:
        return set()
    return set(SavedJob.objects.filter(user=user).order_by().values_list("job_id", flat=True))


SEARCH_MAX_WORDS = 8  # a pasted paragraph shouldn't turn into dozens of database conditions


def picked(request, name, allowed):
    """The values chosen for a multi-pick filter (e.g. ?role=product&role=strategy), in menu order.

    Unknown values are dropped, so an old or mistyped link still shows jobs instead of an error."""
    chosen = set(request.GET.getlist(name))
    return [value for value in allowed if value in chosen]


def job_list(request):
    """All open jobs, newest first, narrowed by an optional keyword search and filters in the URL (#26, #76).

    - ?q=<words>: every word must appear in the job title, the company name or the location (any case).
    - ?role=…&role=…: role types; several can be picked, a job matches any of them. Same for ?stage=… (company stage).
    - ?industry=…&industry=…: the company's industry; several can be picked. Only industries with open jobs show.
    - ?location=<location>: one location from the dropdown.
    Search and filters combine (a job must match all of them) and live in the address, so a link can be shared.
    Public: logged-out visitors can browse too (#71).
    """
    jobs = Job.objects.open().select_related("company")  # open jobs only; one query for jobs and their companies
    locations = list(Job.objects.open().order_by("location").values_list("location", flat=True).distinct())

    q = " ".join(request.GET.get("q", "").split())[:100]
    roles = picked(request, "role", Job.RoleType.values)
    stages = picked(request, "stage", Company.Stage.values)
    industries_with_jobs = set(Job.objects.open().exclude(company__industry="").values_list("company__industry", flat=True))
    industry_choices = [(value, label) for value, label in Company.Industry.choices if value in industries_with_jobs]
    industries = picked(request, "industry", [value for value, _ in industry_choices])
    location = request.GET.get("location", "")
    if location not in locations:
        location = ""

    for word in q.split()[:SEARCH_MAX_WORDS]:
        jobs = jobs.filter(
            Q(title__icontains=word) | Q(company__name__icontains=word) | Q(location__icontains=word)
        )
    if roles:
        jobs = jobs.filter(role_type__in=roles)
    if stages:
        jobs = jobs.filter(company__stage__in=stages)
    if industries:
        jobs = jobs.filter(company__industry__in=industries)
    if location:
        jobs = jobs.filter(location=location)

    # AI-personalised board: with a search profile, "For you" (best matches first, with the reasons) is the default
    # view; ?view=all shows every job newest first. Ranking is plain code over the open jobs: no AI call here.
    profile = search_profile(request.user)
    view = "all" if profile is None or request.GET.get("view") == "all" else "for-you"
    jobs = list(jobs)
    if view == "for-you":
        rows = [(job, reasons) for job, _, reasons in rank(jobs, profile)]
    else:
        rows = [(job, match(job, profile)[1]) for job in jobs]
    match_count = sum(1 for job, _ in rows if match(job, profile)[0] >= GOOD_MATCH) if profile else 0

    return render(request, "jobs/job_list.html", {
        "jobs": jobs,
        "rows": rows,
        "view": view,
        "personalised": profile is not None,
        "match_count": match_count,
        "role_choices": Job.RoleType.choices,
        "stage_choices": Company.Stage.choices,
        "industry_choices": industry_choices,
        "locations": locations,
        "selected": {"q": q, "roles": roles, "stages": stages, "industries": industries, "location": location},
        "filters_active": bool(q or roles or stages or industries or location),
        # Which of these jobs I already saved, so their button says "Saved" instead of "Save" (issue #28).
        "saved_job_ids": saved_job_ids(request.user),
    })


def job_detail(request, pk):
    """Everything about one job. An unknown job id shows the normal "not found" page.

    Closed jobs (no longer on the company's careers page) still open, e.g. from a tracker, with a notice."""
    job = get_object_or_404(Job.objects.select_related("company"), pk=pk)
    company = job.company
    # Below the job (Wellfound-style): a few more jobs at the same company, and similar roles elsewhere,
    # same role type first from the same industry. Two small queries, never one per job.
    more_here = list(company.jobs.open().exclude(pk=job.pk)[:3])
    similar = Job.objects.open().select_related("company").filter(role_type=job.role_type).exclude(company=company)
    if company.industry:
        similar = similar.order_by(
            Case(When(company__industry=company.industry, then=0), default=1), "-posted_date", "-id"
        )
    similar = list(similar[:3])
    # The banner's "Description · Stage · Location" line (#77); parts the company doesn't have are left out.
    banner_meta = [part for part in (company.description, company.get_stage_display(), company.location) if part]
    return render(request, "jobs/job_detail.html", {
        "job": job,
        "banner_meta": banner_meta,
        "more_here": more_here,
        "similar": similar,
        # "At a glance" (AI summary of the description): shown if up to date; otherwise the page asks for one in
        # the background (job_glance below) and shows the full description meanwhile.
        "glance": job.glance if at_a_glance.glance_is_current(job) else None,
        "match_reasons": match(job, search_profile(request.user))[1],
        "needs_glance": at_a_glance.needs_glance(job),
        "saved_job_ids": saved_job_ids(request.user),
    })


def company_list(request):
    """Every company, A to Z, with how many open jobs each has (counted in the same query).

    Like YC's company directory: a search box and Industry chips (?q=…&industry=…, several industries allowed)."""
    companies = Company.objects.annotate(job_count=Count("jobs", filter=Q(jobs__is_open=True))).order_by("name")
    present = set(Company.objects.exclude(industry="").values_list("industry", flat=True))
    industry_choices = [(value, label) for value, label in Company.Industry.choices if value in present]
    industries = picked(request, "industry", [value for value, _ in industry_choices])
    q = " ".join(request.GET.get("q", "").split())[:100]
    for word in q.split()[:SEARCH_MAX_WORDS]:
        companies = companies.filter(Q(name__icontains=word) | Q(description__icontains=word) | Q(location__icontains=word))
    if industries:
        companies = companies.filter(industry__in=industries)
    return render(request, "jobs/company_list.html", {
        "companies": companies,
        "industry_choices": industry_choices,
        "selected": {"q": q, "industries": industries},
        "filters_active": bool(q or industries),
        "total": Company.objects.count(),
    })


def company_detail(request, pk):
    """One company: what it does, its stage, and all its open jobs (newest first).
    An unknown company id shows the normal "not found" page."""
    company = get_object_or_404(Company, pk=pk)
    jobs = list(company.jobs.open())  # open jobs only; Job's default ordering is newest first
    # "What they hire for" in the facts card: open jobs per role type, most first.
    counts = {}
    for job in jobs:
        counts[job.get_role_type_display()] = counts.get(job.get_role_type_display(), 0) + 1
    hiring_for = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return render(request, "jobs/company_detail.html", {
        "company": company,
        "jobs": jobs,
        "hiring_for": hiring_for,
        "saved_job_ids": saved_job_ids(request.user),  # for each row's Save button (#78)
    })


@require_POST
def job_glance(request, pk):
    """Make (or reuse) the job's "At a glance" summary and return it as a piece of the page.

    The job page calls this in the background on a job's first visit, so the page itself never waits for the AI.
    One summary per job, saved, so the AI is called at most once per job (again only if its description changes).
    """
    job = get_object_or_404(Job.objects.select_related("company"), pk=pk)
    glance, ai_error = (job.glance if at_a_glance.glance_is_current(job) else None), False
    if glance is None and job.description:
        try:
            glance = at_a_glance.make_glance(job)
        except AIError:
            ai_error = True
    return render(request, "jobs/_glance.html", {"job": job, "glance": glance, "ai_error": ai_error})
