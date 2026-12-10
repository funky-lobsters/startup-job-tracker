"""`python manage.py seed`: create the grader accounts and load the real startup jobs.

Idempotent: safe to run any number of times. It never duplicates accounts; it just makes sure
each grader account exists with the right password and permissions.

Passwords come from environment variables (never from the repo):
  GRADER_ADMIN_EMAIL     (default admin@example.com)
  GRADER_ADMIN_PASSWORD  required to create/update the admin account
  GRADER_MEMBER_EMAIL    (default member@example.com)
  GRADER_MEMBER_PASSWORD required to create/update the member account
If a password is missing, that account is skipped with a warning (the command still succeeds,
so a missing variable never stops the app from starting on Render).

Demo data (issue #90): the 10 fake demo companies in jobs/demo_data.py are only added when SEED_DEMO_DATA=true
(a laptop with no internet). Staging and production show real startups only.

Real jobs (issue #67): after the accounts, it loads the real startups in jobs/data/startups.csv and
runs `import_jobs` for them. Render runs seed on every start, so staging and production pick up new and closed jobs by
themselves. A problem with the import is only a warning; it never stops seed or the site. Turn it off with
`--skip-real-jobs` or SEED_IMPORTS_REAL_JOBS=false. It is always off in tests (no network).

Time limit (issue #69): Render waits for seed before the site answers, so the job import and the logo colours share a
total budget of SEED_IMPORT_SECONDS (default 30). After it, no new company or logo is started; the ones left over are
listed and get their turn on the next start (longest-waiting first) or in the daily "Refresh startups" GitHub Action,
which has no limit. Each web request made from seed also gives up after 8 seconds (jobs/job_boards.py,
QUICK_TIMEOUT_SECONDS; the standalone `import_jobs` keeps 20), and a logo that couldn't be read is retried here only
after a week.
"""

import os
import time
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction

from jobs.demo_data import load_demo_jobs

REAL_STARTUPS_CSV = Path(settings.BASE_DIR) / "jobs" / "data" / "startups.csv"

GRADER_ACCOUNTS = [
    # (label, email env var, default email, password env var, is admin)
    ("admin", "GRADER_ADMIN_EMAIL", "admin@example.com", "GRADER_ADMIN_PASSWORD", True),
    ("member", "GRADER_MEMBER_EMAIL", "member@example.com", "GRADER_MEMBER_PASSWORD", False),
]


class Command(BaseCommand):
    help = "Create or update the grader accounts and real startup jobs (demo data only if SEED_DEMO_DATA). Safe to rerun."

    def add_arguments(self, parser):
        parser.add_argument("--skip-real-jobs", action="store_true",
                            help="Don't load the real startups or import their jobs (no network needed).")

    def handle(self, *args, **options):
        self.create_accounts_and_demo_data()
        if settings.SEED_IMPORTS_REAL_JOBS and not options["skip_real_jobs"]:
            self.import_real_jobs()
        self.stdout.write(self.style.SUCCESS("Seed complete."))

    def import_real_jobs(self):
        """Load the real startups and import their open jobs (issue #67).

        Runs after the accounts (and any demo data) are saved, outside their transaction, so a problem here can never undo
        them. Any problem (network down, a job board failing, a bad file) is only a warning: seed runs every time the
        app starts on Render, and the site must start anyway.
        """
        # One total time limit for the import and the logos, so a slow website can never keep the site from waking up
        # (issue #69). The daily "Refresh startups" GitHub Action refreshes every company without a limit (issue #108).
        deadline = time.monotonic() + settings.SEED_IMPORT_SECONDS

        def seconds_left():
            return max(0.0, deadline - time.monotonic())

        try:
            call_command("import_companies", str(REAL_STARTUPS_CSV), stdout=self.stdout, stderr=self.stderr)
            call_command("import_jobs", max_seconds=seconds_left(), stdout=self.stdout, stderr=self.stderr)
        except Exception as error:
            self.stderr.write(self.style.WARNING(f"Real job import skipped ({type(error).__name__}: {error})."))
        try:
            # New companies get their house colour from their logo (issue #73). Only companies never tried, or not for a
            # week (a logo that can't be read isn't retried on every start), within what's left of the time limit.
            call_command("pick_brand_tints", new_only=True, max_seconds=seconds_left(),
                         stdout=self.stdout, stderr=self.stderr)
        except Exception as error:
            self.stderr.write(self.style.WARNING(f"House colours skipped ({type(error).__name__}: {error})."))

    @transaction.atomic
    def create_accounts_and_demo_data(self):
        User = get_user_model()
        for label, email_var, default_email, password_var, is_admin in GRADER_ACCOUNTS:
            email = (os.environ.get(email_var) or default_email).strip().lower()
            password = os.environ.get(password_var)
            if not password:
                self.stderr.write(self.style.WARNING(f"Skipped {label} account: {password_var} is not set."))
                continue

            user = User.objects.filter(email__iexact=email).first()
            created = user is None
            if created:
                user = User(email=email)
            user.is_active = True
            user.is_staff = is_admin
            user.is_superuser = is_admin
            if created or not user.check_password(password):
                user.set_password(password)
            user.save()
            self.stdout.write(f"{'Created' if created else 'Checked'} {label} account: {email}")

        # Demo data: fake companies and jobs, only when turned on (issue #90). Never duplicated on re-runs.
        if settings.SEED_DEMO_DATA:
            companies_created, jobs_created = load_demo_jobs()
            self.stdout.write(f"Demo data: {companies_created} companies and {jobs_created} jobs added.")
