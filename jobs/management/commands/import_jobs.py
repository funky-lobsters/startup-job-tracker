"""`python manage.py import_jobs`: pull open jobs from each company's careers page (issue #34).

For every company with a careers page on Greenhouse, Lever, Ashby or YC's job board (the `careers_url` field, set by hand in
the admin or by `import_companies` from a `careers_url` column), it reads the board's public job list and:

- creates jobs it hasn't seen before, and updates the ones it has (matched by the link to the posting, so
  running it twice creates no duplicates);
- marks jobs that are no longer on the board as **closed** (also when a company moves to another job board, or its
  careers page is removed or is not on a supported board), which hides them from /jobs/, the home page,
  company pages and "For you" (saved jobs stay in people's trackers, labelled "No longer listed");
- by default only imports roles that fit MBA students (product, strategy, operations, VC / investing and
  other business roles), skipping engineering, design and research. `--all-roles` imports everything.

Companies on other careers sites are skipped and listed. If one company's board can't be read (or holds data we
can't handle), the others still import, and that company's jobs are left as they were.

Options:
  --company "Ramp"   only this company (exact name)
  --all-roles        also import engineering, design and research roles
  --dry-run          show what would change without saving anything
  --max-seconds 30   stop starting new companies after this many seconds (used when the app starts, issue #69);
                     companies that waited longest since their last refresh go first, so every run makes progress
  --no-page-reading  don't let the AI read careers pages that aren't job boards (they're left unchanged)

Careers pages that aren't a job board we know (a startup's own site, a Notion page, ...) are read by the AI
(jobs/page_reader.py, issue #108), only when the page changed since last time. Not when run with --max-seconds (the
app's start-up must stay quick): the daily "Refresh startups" GitHub Action does those.
"""

import time


from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from jobs import page_reader
from jobs.job_boards import JobBoardError, RateLimited, careers_url_for, classify_role, fetch_jobs, parse_careers_url
from jobs.models import Company, Job


class DryRun(Exception):
    """Raised inside the transaction to undo a --dry-run."""


class Command(BaseCommand):
    help = "Import open jobs from companies' Greenhouse / Lever / Ashby careers pages."

    def add_arguments(self, parser):
        parser.add_argument("--company", help="Only import this company (exact name).")
        parser.add_argument("--all-roles", action="store_true", help="Also import engineering, design and research roles.")
        parser.add_argument("--dry-run", action="store_true", help="Show what would change without saving.")
        parser.add_argument("--no-page-reading", action="store_true",
                            help="Don't let the AI read careers pages that aren't job boards.")
        parser.add_argument("--max-seconds", type=float, default=None,
                            help="Stop starting new companies after this many seconds (longest-waiting first).")

    def handle(self, *args, **options):
        companies = Company.objects.order_by("name")
        if options["company"]:
            companies = companies.filter(name=options["company"])
            if not companies.exclude(careers_url=""):
                raise CommandError(f"No company named {options['company']!r} with a careers page.")
        if not companies.exclude(careers_url=""):
            self.stdout.write(self.style.WARNING("No companies have a careers page yet, so there is nothing to import."))
        dry_run = self.dry_run = options["dry_run"]
        deadline = None
        if options["max_seconds"] is not None:
            deadline = time.monotonic() + options["max_seconds"]
            companies = companies.order_by(F("jobs_refreshed_at").asc(nulls_first=True), "name")

        totals = {"created": 0, "updated": 0, "closed": 0, "skipped_roles": 0}
        problems = []
        left_for_later = []
        slowed_down = set()
        for company in companies:
            board = parse_careers_url(company.careers_url)
            if board is None and company.careers_url:
                reads_pages = page_reader.enabled() and not options["no_page_reading"] and deadline is None
                if reads_pages:
                    try:
                        self.import_careers_page(company, dry_run, options["all_roles"], totals, problems)
                    except Exception as error:  # an odd page or feed never stops the other companies
                        problems.append(f"{company.name}: unexpected problem with its careers page "
                                        f"({type(error).__name__}: {error}). Its jobs were left unchanged.")
                        self.tried(company)
                    continue
                if company.careers_page_fingerprint or company.jobs.filter(source=Job.Source.WEBSITE, is_open=True).exists():
                    why = ("the app is starting up" if deadline is not None else
                           "page reading is switched off" if not page_reader.enabled() or options["no_page_reading"] else "")
                    problems.append(f"{company.name}: careers page is read by the AI, not this run ({why}). "
                                    "Its jobs were left unchanged.")
                    continue
            if board is None:
                # No careers page any more, or one we can't read: jobs we imported for it before can't be kept
                # up to date, so they are closed (jobs added by hand are never touched).
                closed = self.save(lambda: self.close_imported_jobs(company, keep=set()), dry_run)
                totals["closed"] += closed
                if company.careers_url:
                    problems.append(f"{company.name}: careers page {company.careers_url} is not on Greenhouse, Lever or Ashby, "
                                    f"skipped ({closed} previously imported jobs closed).")
                elif closed:
                    self.stdout.write(f"{company.name}: no careers page any more, {closed} previously imported jobs closed.")
                continue
            provider, board_name = board
            if deadline is not None and time.monotonic() >= deadline:
                # Time is up: no new download starts (companies without a board above need no network, so they still run).
                left_for_later.append(company.name)
                continue
            if provider in slowed_down:
                problems.append(f"{company.name}: skipped this run ({provider.label} asked us to slow down). "
                                "Its jobs were left unchanged.")
                continue
            try:
                quick = {"quick": True} if deadline is not None else {}
                if provider == Job.Source.YC:  # YC needs a page download per description: skip the ones we have
                    postings = fetch_jobs(provider, board_name, have_descriptions=set(
                        company.jobs.exclude(description="").values_list("apply_url", flat=True)), **quick)
                else:
                    postings = fetch_jobs(provider, board_name, **quick)
                counts = self.save(lambda: self.import_company(company, provider, postings, options["all_roles"]), dry_run)
            except RateLimited as error:
                slowed_down.add(provider)  # don't keep knocking: the rest of this board's companies wait for next run
                problems.append(f"{company.name}: {error}. Its jobs were left unchanged.")
                self.tried(company)
                continue
            except JobBoardError as error:
                problems.append(f"{company.name}: {error}. Its jobs were left unchanged.")
                self.tried(company)
                continue
            except Exception as error:  # odd data in one feed, a database error, ...: never stop the other companies
                problems.append(f"{company.name}: unexpected problem ({type(error).__name__}: {error}). "
                                "Its jobs were left unchanged.")
                self.tried(company)
                continue
            for key in totals:
                totals[key] += counts[key]
            self.stdout.write(
                f"{company.name} ({provider.label}): {counts['created']} new, {counts['updated']} updated, "
                f"{counts['unchanged']} unchanged, {counts['closed']} closed, "
                f"{counts['skipped_roles']} engineering/design/other roles skipped."
            )

        if left_for_later:
            self.stdout.write(f"Time limit reached: {len(left_for_later)} companies left for the next run "
                              f"({', '.join(left_for_later[:10])}{', ...' if len(left_for_later) > 10 else ''}).")
        for line in problems:
            self.stdout.write(self.style.WARNING(line))
        prefix = "Dry run, nothing saved. Would have: " if options["dry_run"] else "Done: "
        self.stdout.write(self.style.SUCCESS(
            f"{prefix}{totals['created']} new, {totals['updated']} updated, {totals['closed']} closed; "
            f"{len(problems)} compan{'y' if len(problems) == 1 else 'ies'} with problems."
        ))

    def import_careers_page(self, company, dry_run, all_roles, totals, problems):
        """A careers page that isn't a job board: the AI reads it (only if it changed); our code checks every job."""
        from jobs.scout import board_owner

        def usable(provider, board_name):  # never another listed company's board (its jobs would show twice)
            owner = board_owner(provider, board_name)
            return owner is None or owner.pk == company.pk

        try:
            result = page_reader.read_careers_page(company.name, company.careers_url, company.careers_page_fingerprint,
                                                   usable_board=usable)
        except page_reader.PageReadError as error:
            problems.append(f"{company.name}: {error}. Its jobs were left unchanged.")
            return
        if result.get("boards"):
            # The page embeds a job board we can read: switch the company to it (exact data, no AI needed from now on).
            for provider, board_name in result["boards"]:
                try:
                    postings = fetch_jobs(provider, board_name)
                except JobBoardError:
                    continue

                def switch(provider=provider, board_name=board_name, postings=postings):
                    Company.objects.filter(pk=company.pk).update(careers_url=careers_url_for(provider, board_name),
                                                                 careers_page_fingerprint="")
                    return self.import_company(company, provider, postings, all_roles)

                counts = self.save(switch, dry_run)
                self.add_up(totals, counts)
                self.stdout.write(f"{company.name}: its careers page uses {provider.label}, switched to it: "
                                  f"{counts['created']} new, {counts['closed']} closed.")
                return
            problems.append(f"{company.name}: its careers page links to a job board we couldn't read. "
                            "Its jobs were left unchanged.")
            return
        if result.get("unchanged"):
            kept = self.save(lambda: self.keep_page_jobs(company), dry_run)
            self.stdout.write(f"{company.name} (careers page): unchanged since last time, {kept} jobs kept (no AI call).")
            return

        had_jobs = company.jobs.filter(source=Job.Source.WEBSITE, is_open=True).exists()
        if not result["postings"] and had_jobs and company.careers_page_empty_reads < 1:
            # Maybe the page didn't load properly this time: leave its jobs, read it again next run.
            if not dry_run:
                Company.objects.filter(pk=company.pk).update(careers_page_empty_reads=company.careers_page_empty_reads + 1)
            self.tried(company)
            problems.append(f"{company.name}: the AI found no jobs on its careers page this time. Its jobs were left "
                            "unchanged; they close only if the next read finds none either.")
            return

        def work():
            counts = self.import_company(company, Job.Source.WEBSITE, result["postings"], all_roles)
            # An empty page's fingerprint isn't kept, so it is read again next time (it may not have loaded properly).
            Company.objects.filter(pk=company.pk).update(
                careers_page_fingerprint=result["fingerprint"] if result["postings"] else "", careers_page_empty_reads=0)
            return counts

        counts = self.save(work, dry_run)
        self.add_up(totals, counts)
        self.stdout.write(
            f"{company.name} (careers page, read by AI): {counts['created']} new, {counts['updated']} updated, "
            f"{counts['unchanged']} unchanged, {counts['closed']} closed, {counts['skipped_roles']} other roles skipped."
        )

    @staticmethod
    def keep_page_jobs(company):
        now = timezone.now()
        kept = Job.objects.filter(company=company, source=Job.Source.WEBSITE, is_open=True).update(last_seen_at=now)
        # The page looks as it did when it last had jobs: an earlier empty read was a glitch, so the count starts over.
        Company.objects.filter(pk=company.pk).update(jobs_refreshed_at=now, careers_page_empty_reads=0)
        return kept

    @staticmethod
    def add_up(totals, counts):
        for key in totals:
            totals[key] += counts.get(key, 0) if counts else 0

    def tried(self, company):
        """A board that failed still goes to the back of the queue, so it can't take every start-up's time budget."""
        if not self.dry_run:
            Company.objects.filter(pk=company.pk).update(jobs_refreshed_at=timezone.now())

    @staticmethod
    def save(work, dry_run):
        """Run `work` in its own database transaction; for a dry run, undo it afterwards. Returns its result."""
        result = None
        try:
            with transaction.atomic():
                result = work()
                if dry_run:
                    raise DryRun
        except DryRun:
            pass
        return result

    @staticmethod
    def close_imported_jobs(company, keep):
        """Close this company's imported jobs whose link is not in `keep`. Jobs added by hand / demo jobs are never touched."""
        return (
            Job.objects.filter(company=company, is_open=True)
            .exclude(source=Job.Source.MANUAL)
            .exclude(apply_url__in=keep)
            .update(is_open=False)
        )

    def import_company(self, company, provider, postings, all_roles):
        now = timezone.now()
        counts = {"created": 0, "updated": 0, "unchanged": 0, "closed": 0, "skipped_roles": 0}
        existing = {job.apply_url: job for job in Job.objects.filter(company=company)}
        # Careers pages: a job whose link changed (the AI gave its own link one day, none the next) is still the same
        # job, so it's matched by its title too and keeps its "first seen" date and people's saved copies. Only jobs
        # whose own link is NOT on today's list can be matched this way (a startup may list the same title in two
        # cities), and the same city wins over just the same title.
        unmatched = []
        if provider == Job.Source.WEBSITE:
            todays = {posting.apply_url for posting in postings}
            unmatched = [job for url, job in existing.items()
                         if job.source == Job.Source.WEBSITE and job.is_open and url not in todays]
        seen = set()

        for posting in postings:
            role_type = None if posting.technical else classify_role(posting.title, posting.department)
            if role_type is None:
                if not all_roles:
                    counts["skipped_roles"] += 1
                    continue
                role_type = Job.RoleType.OTHER
            if posting.apply_url in seen:
                continue  # the same posting listed twice on one board
            seen.add(posting.apply_url)

            job = existing.get(posting.apply_url)
            if job is None and unmatched:
                job = same_job(unmatched, posting)
                if job is not None:
                    unmatched.remove(job)
                    job.apply_url = posting.apply_url  # keep the job, with its new link
            fields = {
                "title": posting.title,
                "location": posting.location,
                "role_type": role_type,
                "posted_date": posting.posted_date,
                "source": provider,
                "is_open": True,
                "department": posting.department[:200],
                "description": posting.description,
                "employment_type": posting.employment_type[:50],
                "workplace_type": posting.workplace_type[:30],
                "compensation": posting.compensation[:300],
            }
            if job is None:
                Job.objects.create(company=company, apply_url=posting.apply_url, last_seen_at=now, **fields)
                counts["created"] += 1
                continue
            if provider == Job.Source.YC and not posting.description:
                fields["description"] = job.description  # YC descriptions are downloaded once and kept
            if provider == Job.Source.WEBSITE:
                fields["posted_date"] = job.posted_date  # careers pages rarely show dates: keep when we first saw it
            changed = any(getattr(job, name) != value for name, value in fields.items())
            for name, value in fields.items():
                setattr(job, name, value)
            job.last_seen_at = now
            job.save()
            counts["updated" if changed else "unchanged"] += 1

        # Imported jobs this board no longer lists (or that no longer pass the role filter) are closed, including
        # ones from a job board the company used before. Jobs added by hand or by the demo seed are never touched.
        counts["closed"] = self.close_imported_jobs(company, keep=seen)
        Company.objects.filter(pk=company.pk).update(jobs_refreshed_at=now)
        return counts


def same_job(jobs, posting):
    """The job (from `jobs`) that a careers-page posting with a new link is: same title and city, else same title."""
    title = page_reader.normalize(posting.title)
    city = page_reader.normalize(posting.location)
    same_title = [job for job in jobs if page_reader.normalize(job.title) == title]
    return next((job for job in same_title if page_reader.normalize(job.location) == city), None) or \
        (same_title[0] if same_title else None)
