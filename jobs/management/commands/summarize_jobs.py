"""`python manage.py summarize_jobs`: make the "At a glance" AI summaries for open jobs that don't have one yet.

Job pages also make their summary by themselves on the first visit; this command fills them in ahead of time,
e.g. right after an import. Each job costs one small AI call, and only once (until its description changes).

Options:
  --limit 50     summarise at most this many jobs in one run (default 50), to keep the cost predictable
"""

from django.conf import settings
from django.core.management.base import BaseCommand

from jobs.glance import make_glance, needs_glance
from jobs.models import Job
from recommendations.ai import AIError


class Command(BaseCommand):
    help = "Make AI 'At a glance' summaries for open jobs that have a description but no summary yet."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=50, help="Most jobs to summarise in this run (default 50).")

    def handle(self, *args, **options):
        if not settings.OPENROUTER_API_KEY:
            self.stdout.write(self.style.WARNING("OPENROUTER_API_KEY is not set: no summaries made."))
            return
        jobs = Job.objects.open().select_related("company").exclude(description="").order_by("-posted_date", "-id")
        made = failed = 0
        for job in jobs.iterator():
            if made + failed >= options["limit"]:
                break
            if not needs_glance(job):
                continue
            try:
                make_glance(job)
                made += 1
            except AIError:
                failed += 1
                self.stdout.write(self.style.WARNING(f"{job.company.name}: '{job.title}': the AI summary failed."))
        self.stdout.write(self.style.SUCCESS(f"Done: {made} summaries made, {failed} failed."))
