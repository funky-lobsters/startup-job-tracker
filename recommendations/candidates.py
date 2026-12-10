"""Which jobs "For you" shows the AI (issue #91).

Before: the 100 newest open jobs, whatever they were. The fake demo jobs (jobs/demo_data.py) are dated recently, so
they were almost always in that list, and the AI often picked them (made-up companies, no real logos). The newest
100 also had nothing to do with the student's profile, so good matches further down the list were never seen.

Now: every open job from a real company is scored with the same plain-code points as the Jobs page's "For you" tab
(jobs/matching.py: role, industry, stage, location, keywords from the student's chips). The best matches go first;
if fewer than the cap match, the list is filled up with the newest other jobs. The AI then picks from that list.

Fake demo companies are left out here too, in case a laptop loads them (SEED_DEMO_DATA=true); issue #90 removed them
from staging and production.
"""

from django.db.models import Q

from jobs.matching import rank
from jobs.models import Job

# The demo companies' websites are made-up example.com addresses, e.g. https://quillstack.example.com
# (jobs/demo_data.py always gives them one). Only the website counts, not the name: a real company that happens to
# share a demo company's name (say a real "Quillstack" at quillstack.io) keeps its jobs.
EXAMPLE_WEBSITE = r"^https?://([^/]*\.)?example\.com(:[0-9]+)?(/|$)"


def real_companies(company="company"):
    """A filter for jobs whose company is not one of the fake demo companies (their website is on example.com).
    `company`: the path to the company from the model being filtered, e.g. "job__company" for saved picks."""
    return ~Q(**{f"{company}__website__iregex": EXAMPLE_WEBSITE})


def real_open_jobs():
    """Open jobs at real companies, newest first, with their company (one query)."""
    return Job.objects.open().filter(real_companies()).select_related("company")


def candidate_jobs(profile, limit):
    """Up to `limit` open real jobs for the AI to choose from: best matches for the profile first, then the newest.

    One database query. The long description and the AI summary aren't needed for the ranking, so they aren't loaded.
    """
    jobs = list(real_open_jobs().defer("description", "glance"))
    return [job for job, _score, _reasons in rank(jobs, profile)[:limit]]
