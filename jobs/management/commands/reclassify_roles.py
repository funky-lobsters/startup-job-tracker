"""`python manage.py reclassify_roles`: sort the imported jobs into roles again from their titles (issue #95).

When the role rules in `classify_role` (jobs/job_boards.py) improve, jobs already in the database keep their old
role until the next import. This command re-sorts them straight away. It:

- only looks at imported jobs (Greenhouse, Lever, Ashby, YC); jobs added by hand or by the demo seed keep the role
  a person picked;
- only ever changes the role field, nothing else (title, dates, open/closed stay as they are);
- leaves a job alone if its title no longer fits any rule (e.g. an engineering job imported with --all-roles);
- is safe to run as often as you like: a second run changes nothing.

Migration jobs/0008 runs the same thing once on every database when the app deploys, so staging and production are
re-sorted without anyone typing this command.

Options:
  --dry-run   show what would change without saving anything
"""

from collections import Counter

from django.core.management.base import BaseCommand

from jobs.job_boards import classify_role
from jobs.models import Job


# Used by migration jobs/0008 (resort_imported_jobs), which passes a queryset of the *historical* Job model.
# Keep this signature, and only use fields that model has (source, title, department, role_type), or old
# migrations will break when a new database is set up.
def reclassify(jobs, dry_run=False):
    """Re-sort the imported jobs in `jobs` (a queryset) from their titles. Returns a Counter of
    (old role, new role) -> number of jobs moved. Only the role_type field is written."""
    moves = Counter()
    changed = []
    for job in jobs.exclude(source="").only("id", "title", "department", "role_type"):
        new_role = classify_role(job.title, job.department)
        if new_role is None or new_role == job.role_type:
            continue
        moves[(job.role_type, str(new_role))] += 1
        job.role_type = str(new_role)
        changed.append(job)
    if changed and not dry_run:
        jobs.model._default_manager.bulk_update(changed, ["role_type"], batch_size=500)
    return moves


class Command(BaseCommand):
    help = "Sort imported jobs into roles again from their titles (only the role changes)."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Show what would change without saving.")

    def handle(self, *args, **options):
        labels = dict(Job.RoleType.choices)
        moves = reclassify(Job.objects.all(), dry_run=options["dry_run"])
        for (old, new), count in sorted(moves.items(), key=lambda item: (-item[1], item[0])):
            self.stdout.write(f"  {count:4d}  {labels.get(old, old)} -> {labels.get(new, new)}")
        verb = "would move" if options["dry_run"] else "moved"
        self.stdout.write(self.style.SUCCESS(f"Done: {verb} {sum(moves.values())} job(s) to a new role."))
        open_jobs = Counter(Job.objects.open().values_list("role_type", flat=True))
        summary = ", ".join(f"{labels[key]} {open_jobs.get(key, 0)}" for key in labels)
        self.stdout.write(f"Open jobs per role{' (before this dry run)' if options['dry_run'] else ''}: {summary}")
