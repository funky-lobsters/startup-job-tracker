from urllib.parse import parse_qsl, urlsplit

from django.core.paginator import Paginator
from django.db.models import Case, Count, Q, When
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.views.decorators.http import require_POST

from recommendations.ai import AIError

from tracker.models import SavedJob

from . import glance as at_a_glance
from .matching import GOOD_MATCH, match, rank
from .locations import dropdown_options, place_options, places_in, resolve_place
from .models import Company, Job


def own_profile(user):
    """The logged-in person's profile, or None (logged out, or never saved one). One query; none when logged out."""
    if not user.is_authenticated:
        return None
    from profiles.models import Profile

    return Profile.objects.filter(user=user).first()


def search_profile(user):
    """The logged-in person's profile if it has preferences to match jobs against (AI-personalised board), else None."""
    profile = own_profile(user)
    return profile if profile is not None and profile.is_personalised else None


def show_search_banner(user, profile):
    """Issue #131: which small banner Home and Jobs show, if any. `profile` comes from own_profile(): no extra query.

    - "ask": logged in, but they haven't said what they're looking for yet (no sentence, no chips);
    - "pick": they wrote a sentence but have no chips (the AI couldn't read it, or they removed every chip), so there
      is nothing to match jobs against yet;
    - "": logged out, or their search is set up (Jobs shows the "My search" tabs instead)."""
    if not user.is_authenticated:
        return ""
    if profile is None or not profile.has_search:
        return "ask"
    return "" if profile.is_personalised else "pick"


def saved_job_ids(user):
    """Ids of the jobs this user saved (none for logged-out visitors), so their button says "Saved"."""
    if not user.is_authenticated:
        return set()
    return set(SavedJob.objects.filter(user=user).order_by().values_list("job_id", flat=True))


SEARCH_MAX_WORDS = 8  # a pasted paragraph shouldn't turn into dozens of database conditions
JOBS_PER_PAGE = 30  # the Jobs page shows 30 at a time (#99): all 300+ at once was ~0.5 MB of HTML and ~1 s on staging


def picked(request, name, allowed):
    """The values chosen for a multi-pick filter (e.g. ?role=product&role=strategy), in menu order.

    Unknown values are dropped, so an old or mistyped link still shows jobs instead of an error."""
    chosen = set(request.GET.getlist(name))
    return [value for value in allowed if value in chosen]


BACK_MAX_LENGTH = 2000  # a list address longer than this isn't one of ours; the back link then just goes to /jobs/


def list_address(request):
    """This Jobs list's own address with its search, filters, view and page, e.g. /jobs/?q=product&role=strategy.

    Job links on the list carry it as ?back=… so the job page's "← All jobs" returns to the same list (#130)."""
    query = request.GET.urlencode()
    return reverse("jobs:list") + (f"?{query}" if query else "")


def safe_back(value):
    """The Jobs list address from a job page's ?back=…, if it is one; otherwise "" (#130).

    Only our own Jobs list (/jobs/ plus a query) is accepted, never another site (https://evil.com, //evil.com),
    another page (/admin/) or a script (javascript:…), so the link can't send anyone elsewhere (no open redirect).
    The query is rebuilt from its parsed parameters, so only plain, encoded text goes back into the page."""
    if not value or len(value) > BACK_MAX_LENGTH:
        return ""
    if not url_has_allowed_host_and_scheme(value, allowed_hosts=set()):
        return ""
    parts = urlsplit(value)
    if parts.scheme or parts.netloc or parts.path != reverse("jobs:list"):
        return ""
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "back"])
    return parts.path + (f"?{query}" if query else "")


def job_list(request):
    """All open jobs, newest first, narrowed by an optional keyword search and filters in the URL (#26, #76).

    - ?q=<words>: every word must appear in the job title, the company name or the location (any case).
    - ?role=…&role=…: role types; several can be picked, a job matches any of them. Same for ?stage=… (company stage).
    - ?industry=…&industry=…: the company's industry; several can be picked. Only industries with open jobs show.
    - ?location=<place>: one place from the dropdown, e.g. new-york or remote (#117). A place matches every spelling
      of it ("New York, NY", "New York City (Remote)", multi-city lists...); see jobs/locations.py.
    - ?page=<n>: 30 jobs per page (#99). Every matching job is filtered (and, on "For you", ranked) first, then the
      page is cut, so the counts cover all matches. A page number that's out of range or not a number never errors.
    Search and filters combine (a job must match all of them) and live in the address, so a link can be shared.
    Public: logged-out visitors can browse too (#71).
    """
    # Open jobs only; one query for the jobs and their companies. The long description and the AI summary are only
    # shown on the job's own page, so they're left out here (they are most of the data for 300+ jobs).
    jobs = Job.objects.open().select_related("company").defer("description", "glance")
    location_counts = {
        row["location"]: row["n"] for row in Job.objects.open().values("location").annotate(n=Count("id")).order_by()
    }
    locations = place_options(location_counts)

    q = " ".join(request.GET.get("q", "").split())[:100]
    roles = picked(request, "role", Job.RoleType.values)
    stages = picked(request, "stage", Company.Stage.values)
    industries_with_jobs = set(Job.objects.open().exclude(company__industry="").values_list("company__industry", flat=True))
    industry_choices = [(value, label) for value, label in Company.Industry.choices if value in industries_with_jobs]
    industries = picked(request, "industry", [value for value, _ in industry_choices])
    location = resolve_place(request.GET.get("location", ""), {key for key, _, _ in locations})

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

    # AI-personalised board: with a search profile, "For you" (best matches first, with the reasons) is the default
    # view; ?view=all shows every job newest first. Ranking is plain code over the open jobs: no AI call here.
    mine = own_profile(request.user)  # loaded once: for the ranking and for the "tell us" banner (#131)
    profile = mine if mine is not None and mine.is_personalised else None
    view = "all" if profile is None or request.GET.get("view") == "all" else "for-you"
    jobs = list(jobs)
    if location:
        jobs = [job for job in jobs if location in places_in(job.location)]
    if view == "for-you":
        rows = [(job, reasons) for job, _, reasons in rank(jobs, profile)]
    else:
        rows = [(job, match(job, profile)[1]) for job in jobs]
    match_count = sum(1 for job, _ in rows if match(job, profile)[0] >= GOOD_MATCH) if profile else 0
    # Each row also gets the reasons without the city, for the one-line "✓ Strategy · Fintech" on phones: the
    # city is already on the card (Dec 11 UX check). On laptops the matching tags are highlighted instead.
    places = {place.lower() for place in profile.location_list()} if profile else set()
    rows = [(job, reasons, [r for r in reasons if r.lower() not in places]) for job, reasons in rows]
    page = Paginator(rows, JOBS_PER_PAGE).get_page(request.GET.get("page"))  # not a number: page 1; too big: last

    return render(request, "jobs/job_list.html", {
        "jobs": jobs,  # every matching job (for the counts); only this page's rows are shown
        "rows": page.object_list,
        "page_obj": page,
        "page_numbers": page.paginator.get_elided_page_range(page.number, on_each_side=1, on_ends=1),
        "view": view,
        "personalised": profile is not None,
        "show_search_banner": show_search_banner(request.user, mine),
        "match_count": match_count,
        "role_choices": Job.RoleType.choices,
        "stage_choices": Company.Stage.choices,
        "industry_choices": industry_choices,
        "locations": dropdown_options(locations, selected=location),
        "selected": {"q": q, "roles": roles, "stages": stages, "industries": industries, "location": location},
        "filters_active": bool(q or roles or stages or industries or location),
        "back": list_address(request),  # job links carry it, so "← All jobs" comes back to this list (#130)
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
    # "← All jobs" returns to the list you came from, at this job (#130); opened directly, it goes to /jobs/.
    # Links to other jobs below pass the same ?back=… along, so the back link still leads to that list.
    back = safe_back(request.GET.get("back", ""))
    return render(request, "jobs/job_detail.html", {
        "job": job,
        "banner_meta": banner_meta,
        "more_here": more_here,
        "similar": similar,
        "back": back,
        "back_url": f"{back}#job-{job.pk}" if back else reverse("jobs:list"),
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
