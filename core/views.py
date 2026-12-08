import logging
import os

from django.db import connection
from django.db.models import Count, Max, Q
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.templatetags.static import static
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from jobs.models import Company, Job
from jobs.views import own_profile, saved_job_ids, show_search_banner

logger = logging.getLogger(__name__)


HOME_JOB_COUNT = 6         # "Latest jobs": two rows of three cards on a laptop
TICKER_COMPANY_COUNT = 12  # "Hiring now": companies with the most open jobs


def latest_job_per_company(jobs, count):
    """The newest job of each of the `count` companies that posted most recently, newest first (issue #97).

    "Newest" follows Job's ordering (-posted_date, -id): on the same day, the job added last wins. Always 3 queries,
    however many jobs or companies there are (no query per company), and no Postgres-only SQL:
    1. each company's newest posting date; the `count`-th newest of those is the cut-off date;
    2. the highest job id per company and day, from the cut-off date on, to settle same-day ties;
    3. the chosen jobs, with their companies (select_related).
    """
    ranked = list(jobs.values("company").annotate(latest=Max("posted_date")).order_by("-latest")[:count])
    if not ranked:
        return []
    cutoff = ranked[-1]["latest"]  # no company older than this can make the list
    newest = {}  # company id -> (posted_date, id) of its newest job
    for row in jobs.filter(posted_date__gte=cutoff).values("company", "posted_date").annotate(top_id=Max("id")):
        newest[row["company"]] = max(newest.get(row["company"], (cutoff, 0)), (row["posted_date"], row["top_id"]))
    ids = [job_id for _, job_id in sorted(newest.values(), reverse=True)[:count]]
    by_id = jobs.filter(pk__in=ids).select_related("company").in_bulk()
    return [by_id[job_id] for job_id in ids]


def home(request):
    """Home page (issue #74), the same for everyone: Golden Gate photo, search, "Hiring now" ticker, latest jobs.

    Public since #71: logged-out visitors see the jobs too; Save leads them to sign up."""
    open_jobs = Job.objects.open()
    newest_jobs = latest_job_per_company(open_jobs, HOME_JOB_COUNT)
    hiring = (
        Company.objects.annotate(open_count=Count("jobs", filter=Q(jobs__is_open=True)))
        .filter(open_count__gt=0)
        .order_by("-open_count", "name")[:TICKER_COMPANY_COUNT]
    )
    return render(request, "core/home.html", {
        "newest_jobs": newest_jobs,
        "open_job_count": open_jobs.count(),
        "hiring": hiring,
        "role_chips": [(value, label) for value, label in Job.RoleType.choices if value != Job.RoleType.OTHER],
        "saved_job_ids": saved_job_ids(request.user),
        # Logged-in students who haven't said what they're looking for yet get a small banner (issue #131).
        "show_search_banner": show_search_banner(request.user, own_profile(request.user)),
    })


@require_safe
def favicon(request):
    """/favicon.ico (#96): browsers and bots ask for it even without a <link rel="icon">; send them our 32px icon."""
    return redirect(static("img/favicon-32.png"))


@never_cache
@require_safe
def health(request):
    """Public health check: which code version is running, and can we reach the database?

    Render sets RENDER_GIT_COMMIT (the full commit id) and RENDER_SERVICE_NAME on each deploy, so this
    shows whether staging and production run the same version. Returns 503 if the database is down.
    It reveals no secrets: only the short commit id, the service name, "ok"/"error", and `real_jobs`: how many
    open jobs came from the real job import (issues #34, #67), to check the import is working without logging in.
    """
    commit = (os.environ.get("RENDER_GIT_COMMIT") or "unknown")[:7]
    service = os.environ.get("RENDER_SERVICE_NAME") or "local"
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        database = "ok"
        real_jobs = Job.objects.open().exclude(source=Job.Source.MANUAL).count()
    except Exception as error:  # any database problem: report it, never crash
        # Log only the kind of error: the message could contain connection details.
        logger.warning("Health check: database unreachable (%s)", type(error).__name__)
        database = "error"
        real_jobs = None
    healthy = database == "ok"
    return JsonResponse(
        {"status": "ok" if healthy else "error", "commit": commit, "service": service, "database": database,
         "real_jobs": real_jobs},
        status=200 if healthy else 503,
    )
