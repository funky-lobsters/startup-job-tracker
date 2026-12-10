"""Issue #90: remove the 10 fake demo companies from the live site.

`seed` used to add them (jobs/demo_data.py) on every start; it no longer does unless SEED_DEMO_DATA=true. This removes
the ones already in a database, with their jobs, and the saved jobs and "For you" picks that pointed at those jobs
(they were made up: their Apply links went nowhere). A company counts as fake only if it has a demo name AND the
demo's made-up example.com website, so a real startup that happens to share a name is never touched.
Running it again changes nothing. Undoing it does nothing (turn on SEED_DEMO_DATA to get demo data back).
"""

from django.db import migrations

# A copy, not an import: a migration must keep working even if jobs/demo_data.py changes later.
DEMO_COMPANIES = {
    "Lanternfish Labs": "https://lanternfish-labs.example.com",
    "Harbor Health AI": "https://harbor-health-ai.example.com",
    "Copperleaf Climate": "https://copperleaf-climate.example.com",
    "Tidewater Ventures": "https://tidewater-ventures.example.com",
    "Quillstack": "https://quillstack.example.com",
    "Bramble Finance": "https://bramble-finance.example.com",
    "Northpine Robotics": "https://northpine-robotics.example.com",
    "Saffron Kitchen OS": "https://saffron-kitchen-os.example.com",
    "Meridian Learning": "https://meridian-learning.example.com",
    "Kestrel Mobility": "https://kestrel-mobility.example.com",
}


def remove_demo_companies(apps, schema_editor):
    Company = apps.get_model("jobs", "Company")
    Job = apps.get_model("jobs", "Job")
    SavedJob = apps.get_model("tracker", "SavedJob")
    SavedRecommendation = apps.get_model("recommendations", "SavedRecommendation")

    fake_ids = [company.pk for company in Company.objects.filter(name__in=DEMO_COMPANIES)
                if company.website == DEMO_COMPANIES[company.name]]
    if not fake_ids:
        return
    fake_jobs = Job.objects.filter(company_id__in=fake_ids)
    SavedJob.objects.filter(job__in=fake_jobs).delete()
    SavedRecommendation.objects.filter(job__in=fake_jobs).delete()
    fake_jobs.delete()
    Company.objects.filter(pk__in=fake_ids).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("jobs", "0010_merge_0009_careers_pages_0009_more_roles"),
        ("tracker", "0001_initial"),
        ("recommendations", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(remove_demo_companies, migrations.RunPython.noop),
    ]
