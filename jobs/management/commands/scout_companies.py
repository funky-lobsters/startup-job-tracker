"""`python manage.py scout_companies`: find young startups that are hiring business roles and add them (issue #108).

See jobs/scout.py for how it works. In short: it finds leads (YC's directory of hiring companies, and the AI's web
search for startups that just raised an early round), checks each one with our own code (a job board we can read,
with at least one open business role), asks the AI to look up stage / industry / location for the ones it keeps,
and adds them with their jobs. It runs every day from the "Refresh startups" GitHub Action.

Options:
  --limit 40               check at most this many leads (each check is a few page downloads and one AI look-up)
  --sources yc,news        where to look for leads (default: both)
  --topics 2               how many news topics to search this run (they take turns day by day; each is one search)
  --since-year 2024        oldest YC batch year to consider (default: two years ago)
  --no-ai                  don't use the AI (no news search; stage and industry come from YC's data)
  --no-page-reading        don't let the AI read startups' own careers pages (job boards only)

Costs (OpenRouter): each AI call with web search costs about one cent, so a run with --limit 40 and 2 topics costs
well under $1. Without OPENROUTER_API_KEY it runs with --no-ai automatically.
"""

from datetime import date

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from jobs import scout
from jobs.scout_ai import NEWS_TOPICS


class Command(BaseCommand):
    help = "Find young startups that are hiring business roles (YC directory + AI web search) and add them."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=40, help="Check at most this many leads.")
        parser.add_argument("--sources", default="yc,news", help="Comma-separated: yc, news.")
        parser.add_argument("--topics", type=int, default=2, help="How many news topics to search this run.")
        parser.add_argument("--since-year", type=int, default=date.today().year - 2, help="Oldest YC batch year.")
        parser.add_argument("--no-ai", action="store_true", help="Don't use the AI.")
        parser.add_argument("--no-page-reading", action="store_true", help="Don't let the AI read careers pages.")
        parser.add_argument("--all-roles", action="store_true", help="Also add startups hiring only engineers/designers.")

    def handle(self, *args, **options):
        sources = {s.strip() for s in options["sources"].split(",") if s.strip()}
        if not sources or sources - {"yc", "news"}:
            raise CommandError("--sources takes yc, news or both (e.g. --sources yc,news).")
        use_ai = bool(settings.OPENROUTER_API_KEY) and not options["no_ai"]
        if not use_ai and not options["no_ai"]:
            self.stdout.write(self.style.WARNING("OPENROUTER_API_KEY is not set: running without the AI."))

        start = date.today().toordinal() % len(NEWS_TOPICS)
        topics = [NEWS_TOPICS[(start + i) % len(NEWS_TOPICS)] for i in range(max(0, min(options["topics"], len(NEWS_TOPICS))))]

        summary = scout.run(sources=sources, limit=max(0, options["limit"]), min_year=options["since_year"],
                            topics=topics, use_ai=use_ai, all_roles=options["all_roles"],
                            read_pages=not options["no_page_reading"], log=self.stdout.write)
        for problem in summary["problems"]:
            self.stdout.write(self.style.WARNING(problem))
        self.stdout.write(self.style.SUCCESS(
            f"Done: {summary['new_leads']} new leads found; checked {summary['checked']}: {summary['added']} added "
            f"({summary['jobs']} jobs), {summary['rejected']} not added, {summary['already_listed']} already on the site, "
            f"{summary['check_by_hand']} to check by hand (admin -> Scout leads)."
        ))
