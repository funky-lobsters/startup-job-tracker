"""`python manage.py pick_brand_tints`: give companies a house colour picked from their logo (issue #73).

Only companies without a colour are changed, so colours the team typed in the admin are kept. `--all` re-picks every
company. A company whose logo can't be read is skipped with a warning (it shows the neutral grey) and is tried again
next time the command runs on its own (the daily "Refresh startups" GitHub Action does that), and by seed once a week.

Seed runs this after the job import while the app starts, with two options that keep the start quick (issue #69):
  --new-only         only companies whose logo was never tried, or last tried over a week ago (oldest first), so a
                     logo that can't be read isn't retried on every start but still gets another chance
  --max-seconds 20   stop starting new logos after this many seconds; the rest are listed and wait for a later run
"""

import time
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db.models import F, Q
from django.utils import timezone

from jobs.models import Company
from jobs.tints import TintError, pick_tint

RETRY_AFTER = timedelta(days=7)  # with --new-only, a logo that couldn't be read is tried again after a week


class Command(BaseCommand):
    help = "Pick each company's light house colour from its logo (only companies that don't have one)."

    def add_arguments(self, parser):
        parser.add_argument("--all", action="store_true", help="Re-pick every company, also ones that have a colour.")
        parser.add_argument("--new-only", action="store_true",
                            help="Only companies whose logo was never tried, or not for a week (used while the app starts).")
        parser.add_argument("--max-seconds", type=float, default=None,
                            help="Stop starting new logos after this many seconds.")

    def handle(self, *args, **options):
        companies = Company.objects.order_by("name")
        if not options["all"]:
            companies = companies.filter(brand_tint="")
        if options["new_only"]:
            companies = companies.filter(
                Q(brand_tint_tried_at__isnull=True) | Q(brand_tint_tried_at__lt=timezone.now() - RETRY_AFTER)
            ).order_by(F("brand_tint_tried_at").asc(nulls_first=True), "name")
        deadline = None if options["max_seconds"] is None else time.monotonic() + options["max_seconds"]
        picked = skipped = 0
        left_for_later = []
        for company in companies:
            if deadline is not None and company.logo_src and time.monotonic() >= deadline:
                # Time is up: no new download starts (a company without a logo needs none, so it is still marked tried).
                left_for_later.append(company.name)
                continue
            try:
                tint = pick_tint(company)
            except TintError as error:
                skipped += 1
                Company.objects.filter(pk=company.pk).update(brand_tint_tried_at=timezone.now())
                self.stdout.write(f"{company.name}: no house colour ({error}); it shows the neutral grey.")
                continue
            Company.objects.filter(pk=company.pk).update(brand_tint=tint, brand_tint_tried_at=timezone.now())
            picked += 1
            self.stdout.write(f"{company.name}: {tint}")
        if left_for_later:
            self.stdout.write(f"Time limit reached: {len(left_for_later)} logos left for the next run "
                              f"({', '.join(left_for_later[:10])}{', ...' if len(left_for_later) > 10 else ''}).")
        self.stdout.write(self.style.SUCCESS(f"House colours: {picked} picked, {skipped} without a usable logo."))
