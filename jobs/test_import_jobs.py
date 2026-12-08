"""Tests for importing real jobs from Greenhouse / Lever / Ashby (issue #34).

No test uses the network: feeds come from saved sample files in jobs/sample_data/job_boards/ (fake jobs in
each provider's real format), and the download function is replaced with a fake.
"""

import json
import os
import tempfile
from datetime import date
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from tracker.models import SavedJob

from .job_boards import JobBoardError, Posting, classify_role, fetch_jobs, parse_careers_url, parse_feed
from .models import Company, Job

SAMPLES = Path(__file__).parent / "sample_data" / "job_boards"
FETCH = "jobs.management.commands.import_jobs.fetch_jobs"


def sample(provider):
    return json.loads((SAMPLES / f"{provider}.json").read_text())


def postings(*items):
    """Postings as fetch_jobs would return them: (title, apply_url) pairs."""
    return [Posting(title=t, location="New York, NY", apply_url=u, posted_date=date(2026, 11, 20)) for t, u in items]


def run(*args):
    out = StringIO()
    call_command("import_jobs", *args, stdout=out)
    return out.getvalue()


class CareersUrlTests(SimpleTestCase):
    def test_recognises_the_three_job_boards(self):
        self.assertEqual(parse_careers_url("https://job-boards.greenhouse.io/faire"), ("greenhouse", "faire"))
        self.assertEqual(parse_careers_url("https://boards.greenhouse.io/faire/jobs/123"), ("greenhouse", "faire"))
        self.assertEqual(parse_careers_url("https://jobs.lever.co/outreach/"), ("lever", "outreach"))
        self.assertEqual(parse_careers_url("https://jobs.ashbyhq.com/linear"), ("ashby", "linear"))

    def test_other_sites_and_junk_are_not_recognised(self):
        for url in ["https://ramp.com/careers", "https://jobs.ashbyhq.com/", "ftp://jobs.lever.co/x",
                    "https://jobs.lever.co/../etc", "", None, "not a url",
                    "https://boards.greenhouse.io/embed/job_board?for=acme"]:
            self.assertIsNone(parse_careers_url(url), url)


class ParseFeedTests(SimpleTestCase):
    def test_greenhouse(self):
        jobs = parse_feed("greenhouse", sample("greenhouse"))
        # The posting with no title and the one with a javascript: link are skipped.
        self.assertEqual([j.title for j in jobs], ["Product Manager, Payments (FAKE)", "Senior Software Engineer (FAKE)",
                                                   "Strategy & Operations Associate (FAKE)"])
        first = jobs[0]
        self.assertEqual(first.location, "New York, NY")
        self.assertEqual(first.apply_url, "https://boards.greenhouse.io/acmefake/jobs/1001")
        self.assertEqual(first.posted_date, date(2026, 11, 20))  # first published, not last updated
        self.assertEqual(jobs[2].posted_date, date(2026, 11, 15))  # falls back to updated_at

    def test_lever(self):
        jobs = parse_feed("lever", sample("lever"))
        self.assertEqual(jobs[0].title, "Investment Associate (FAKE)")
        self.assertEqual(jobs[0].location, "Boston, MA")
        self.assertEqual(jobs[0].apply_url, "https://jobs.lever.co/acmefake/aaa-1")
        self.assertEqual(jobs[0].posted_date, date(2025, 11, 24))

    def test_ashby_skips_unlisted_jobs_and_marks_remote(self):
        jobs = parse_feed("ashby", sample("ashby"))
        self.assertEqual([j.title for j in jobs], ["Chief of Staff (FAKE)", "Account Executive, Strategic (FAKE)"])
        self.assertEqual(jobs[1].location, "Remote")
        self.assertEqual(jobs[0].posted_date, date(2026, 11, 28))

    def test_unexpected_format_is_a_clear_error(self):
        with self.assertRaises(JobBoardError):
            parse_feed("greenhouse", {"something": "else"})
        with self.assertRaises(JobBoardError):
            parse_feed("lever", {"jobs": "not a list of postings"})

    def test_odd_values_become_a_clear_error_not_a_crash(self):
        for created_at in [float("nan"), 10**18]:
            bad = [{"text": "Product Manager", "hostedUrl": "https://jobs.lever.co/acmefake/x", "createdAt": created_at}]
            with self.assertRaises(JobBoardError):
                parse_feed("lever", bad)

    def test_download_problems_become_job_board_errors(self):
        with patch("jobs.job_boards.urlopen", side_effect=TimeoutError("timed out")):
            with self.assertRaises(JobBoardError):
                fetch_jobs("ashby", "acmefake")


class ClassifyRoleTests(SimpleTestCase):
    def test_business_roles(self):
        cases = {
            "Product Manager | Bill Pay": Job.RoleType.PRODUCT,
            "Director of Product Strategy": Job.RoleType.PRODUCT,
            "Chief of Staff to the CEO": Job.RoleType.STRATEGY,
            "Corporate Development Lead": Job.RoleType.STRATEGY,
            "Strategy & Operations Senior Associate": Job.RoleType.STRATEGY,
            "Revenue Operations": Job.RoleType.OPERATIONS,
            "Investment Associate": Job.RoleType.VC_INVESTING,
            "MBA Venture Fellow": Job.RoleType.VC_INVESTING,
            "Account Executive | Strategic": Job.RoleType.SALES_BD,  # "Strategic" = big customers, not strategy
            "Customer Success Manager, Strategic": Job.RoleType.OTHER,
            "Senior Product & Regulatory Counsel - Investment Products": Job.RoleType.OTHER,
            "Field Marketing Manager, Europe": Job.RoleType.GROWTH_MARKETING,
        }
        for title, expected in cases.items():
            self.assertEqual(classify_role(title), expected, title)

    def test_technical_roles_are_skipped(self):
        for title in ["Senior Software Engineer", "Product Designer", "Data Scientist", "Product Engineer Intern",
                      "Staff Machine Learning Researcher"]:
            self.assertIsNone(classify_role(title), title)


class ImportJobsCommandTests(TestCase):
    def setUp(self):
        self.acme = Company.objects.create(name="Acme Fake", careers_url="https://job-boards.greenhouse.io/acmefake")

    def test_imports_business_roles_from_a_real_shaped_feed(self):
        with patch(FETCH, return_value=parse_feed("greenhouse", sample("greenhouse"))):
            output = run()
        jobs = {job.title: job for job in Job.objects.all()}
        self.assertEqual(set(jobs), {"Product Manager, Payments (FAKE)", "Strategy & Operations Associate (FAKE)"})
        pm = jobs["Product Manager, Payments (FAKE)"]
        self.assertEqual(pm.company, self.acme)
        self.assertEqual(pm.role_type, Job.RoleType.PRODUCT)
        self.assertEqual(pm.source, Job.Source.GREENHOUSE)
        self.assertTrue(pm.is_open)
        self.assertIsNotNone(pm.last_seen_at)
        self.assertIn("Acme Fake (Greenhouse): 2 new", output)
        self.assertIn("1 engineering/design/other roles skipped", output)

    def test_all_roles_option_also_imports_engineering(self):
        with patch(FETCH, return_value=parse_feed("greenhouse", sample("greenhouse"))):
            run("--all-roles")
        engineer = Job.objects.get(title="Senior Software Engineer (FAKE)")
        self.assertEqual(engineer.role_type, Job.RoleType.OTHER)

    def test_running_twice_creates_no_duplicates_and_updates_changes(self):
        with patch(FETCH, return_value=postings(("Product Manager", "https://x.example.com/1"))):
            run()
        with patch(FETCH, return_value=postings(("Senior Product Manager", "https://x.example.com/1"))):
            output = run()
        self.assertEqual(Job.objects.count(), 1)
        self.assertEqual(Job.objects.get().title, "Senior Product Manager")  # matched by link, title updated
        self.assertIn("0 new, 1 updated", output)

    def test_same_title_twice_is_allowed(self):
        # e.g. one posting per city: different links, same title.
        with patch(FETCH, return_value=postings(("Product Manager", "https://x.example.com/ny"),
                                                ("Product Manager", "https://x.example.com/sf"))):
            run()
        self.assertEqual(Job.objects.filter(title="Product Manager").count(), 2)

    def test_jobs_no_longer_listed_are_closed_and_come_back_if_relisted(self):
        with patch(FETCH, return_value=postings(("Product Manager", "https://x.example.com/1"),
                                                ("Chief of Staff", "https://x.example.com/2"))):
            run()
        with patch(FETCH, return_value=postings(("Product Manager", "https://x.example.com/1"))):
            output = run()
        self.assertFalse(Job.objects.get(apply_url="https://x.example.com/2").is_open)
        self.assertIn("1 closed", output)
        with patch(FETCH, return_value=postings(("Product Manager", "https://x.example.com/1"),
                                                ("Chief of Staff", "https://x.example.com/2"))):
            run()
        self.assertTrue(Job.objects.get(apply_url="https://x.example.com/2").is_open)

    def test_never_closes_jobs_added_by_hand_or_by_the_demo_seed(self):
        manual = Job.objects.create(company=self.acme, title="Founding PM", location="NY", posted_date=date(2026, 11, 1),
                                    apply_url="https://acme.example.com/careers/pm")
        with patch(FETCH, return_value=postings(("Chief of Staff", "https://x.example.com/2"))):
            run()
        manual.refresh_from_db()
        self.assertTrue(manual.is_open)

    def test_one_company_failing_does_not_stop_the_others_or_close_its_jobs(self):
        other = Company.objects.create(name="Beta Fake", careers_url="https://jobs.ashbyhq.com/betafake")
        old = Job.objects.create(company=self.acme, title="Chief of Staff", location="NY", posted_date=date(2026, 11, 1),
                                 apply_url="https://x.example.com/old", source=Job.Source.GREENHOUSE)

        def fake_fetch(provider, board):
            if board == "acmefake":
                raise JobBoardError("could not download the job board (TimeoutError: timed out)")
            return postings(("Product Manager", "https://y.example.com/1"))

        with patch(FETCH, side_effect=fake_fetch):
            output = run()
        self.assertTrue(Job.objects.filter(company=other, title="Product Manager").exists())
        old.refresh_from_db()
        self.assertTrue(old.is_open)  # a network problem never closes jobs
        self.assertIn("Acme Fake: could not download the job board", output)
        self.assertIn("1 company with problems", output)

    def test_unexpected_error_in_one_company_does_not_stop_the_others(self):
        Company.objects.create(name="Beta Fake", careers_url="https://jobs.ashbyhq.com/betafake")
        real_classify = classify_role

        def classify(title, department=""):
            if title == "Boom":
                raise RuntimeError("something odd")
            return real_classify(title, department)

        def fake_fetch(provider, board):
            title = "Boom" if board == "acmefake" else "Product Manager"
            return postings((title, f"https://{board}.example.com/1"))

        with patch(FETCH, side_effect=fake_fetch), patch("jobs.management.commands.import_jobs.classify_role", classify):
            output = run()
        self.assertTrue(Job.objects.filter(company__name="Beta Fake").exists())
        self.assertIn("Acme Fake: unexpected problem (RuntimeError: something odd)", output)

    def test_jobs_from_a_previous_job_board_are_closed_when_a_company_moves(self):
        old = Job.objects.create(company=self.acme, title="Chief of Staff", location="NY", posted_date=date(2026, 11, 1),
                                 apply_url="https://jobs.lever.co/acmefake/old", source=Job.Source.LEVER)
        with patch(FETCH, return_value=postings(("Product Manager", "https://x.example.com/1"))):
            run()  # Acme's careers page is now on Greenhouse
        old.refresh_from_db()
        self.assertFalse(old.is_open)

    def test_imported_jobs_are_closed_when_the_careers_page_is_removed_or_unsupported(self):
        with patch(FETCH, return_value=postings(("Product Manager", "https://x.example.com/1"))):
            run()
        manual = Job.objects.create(company=self.acme, title="Founding PM", location="NY", posted_date=date(2026, 11, 1),
                                    apply_url="https://acme.example.com/careers/pm")
        self.acme.careers_url = "https://acme.example.com/careers"  # moved to a site we can't read
        self.acme.save()
        with patch(FETCH) as fake:
            output = run()
        fake.assert_not_called()
        self.assertFalse(Job.objects.get(apply_url="https://x.example.com/1").is_open)
        self.assertTrue(Job.objects.get(pk=manual.pk).is_open)  # added by hand: never closed
        self.assertIn("1 previously imported jobs closed", output)

        Job.objects.filter(apply_url="https://x.example.com/1").update(is_open=True)
        self.acme.careers_url = ""  # careers page removed
        self.acme.save()
        with patch(FETCH):
            output = run("--dry-run")
        self.assertTrue(Job.objects.get(apply_url="https://x.example.com/1").is_open)  # dry run saves nothing
        with patch(FETCH):
            output = run()
        self.assertFalse(Job.objects.get(apply_url="https://x.example.com/1").is_open)
        self.assertIn("no careers page any more, 1 previously imported jobs closed", output)

    def test_other_careers_sites_are_skipped_and_reported(self):
        Company.objects.create(name="Gamma Fake", careers_url="https://gamma.example.com/careers")
        with patch(FETCH, return_value=[]) as fake:
            output = run()
        self.assertIn("Gamma Fake: careers page https://gamma.example.com/careers is not on Greenhouse, Lever or Ashby", output)
        self.assertEqual(fake.call_count, 1)  # only Acme's board was downloaded

    def test_dry_run_saves_nothing(self):
        with patch(FETCH, return_value=postings(("Product Manager", "https://x.example.com/1"))):
            output = run("--dry-run")
        self.assertFalse(Job.objects.exists())
        self.assertIn("Dry run, nothing saved", output)

    def test_company_option(self):
        Company.objects.create(name="Beta Fake", careers_url="https://jobs.ashbyhq.com/betafake")
        with patch(FETCH, return_value=postings(("Product Manager", "https://x.example.com/1"))) as fake:
            run("--company", "Beta Fake")
        fake.assert_called_once_with("ashby", "betafake")
        with self.assertRaises(CommandError):
            run("--company", "Nobody")

    def test_no_companies_with_careers_pages(self):
        Company.objects.all().delete()
        with patch(FETCH) as fake:
            output = run()
        fake.assert_not_called()
        self.assertIn("nothing to import", output)


class ClosedJobsAreHiddenTests(TestCase):
    """Closed jobs disappear from lists and the AI, but a saved one can still be opened."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(email="seeker@example.com", password="s3cure-pass-123")
        self.client.force_login(self.user)
        self.company = Company.objects.create(name="Acme Fake")
        self.open_job = Job.objects.create(company=self.company, title="Open Role", location="Open City",
                                           posted_date=date(2026, 11, 20), apply_url="https://x.example.com/open")
        self.closed_job = Job.objects.create(company=self.company, title="Closed Role", location="Closed City",
                                             posted_date=date(2026, 11, 21), apply_url="https://x.example.com/closed",
                                             is_open=False)

    def test_hidden_from_jobs_list_and_location_filter(self):
        response = self.client.get(reverse("jobs:list"))
        self.assertContains(response, "Open Role")
        self.assertNotContains(response, "Closed Role")
        self.assertNotContains(response, "Closed City")

    def test_hidden_from_home_page(self):
        response = self.client.get(reverse("home"))
        self.assertEqual(list(response.context["newest_jobs"]), [self.open_job])

    def test_hidden_from_company_page_and_job_count(self):
        response = self.client.get(reverse("jobs:company_detail", args=[self.company.pk]))
        self.assertNotContains(response, "Closed Role")
        companies = self.client.get(reverse("jobs:company_list")).context["companies"]
        self.assertEqual(companies[0].job_count, 1)

    def test_not_sent_to_the_ai(self):
        from profiles.models import Profile
        from recommendations.views import load_inputs

        Profile.objects.create(user=self.user, about="MBA student looking for finance roles")
        (_, jobs, _), problem = load_inputs(self.user)
        self.assertIsNone(problem)
        self.assertEqual(jobs, [self.open_job])

    def test_saved_for_you_picks_hide_jobs_that_closed(self):
        from profiles.models import Profile
        from recommendations.models import RecommendationSet, SavedRecommendation

        Profile.objects.create(user=self.user, about="MBA student looking for finance roles")
        picks = RecommendationSet.objects.create(user=self.user, fingerprint="old")
        SavedRecommendation.objects.create(recommendation_set=picks, job=self.open_job, reason="Fits you", rank=0)
        SavedRecommendation.objects.create(recommendation_set=picks, job=self.closed_job, reason="Also fits", rank=1)
        response = self.client.get(reverse("recommendations:list"))
        self.assertContains(response, "Open Role")
        self.assertNotContains(response, "Closed Role")

    def test_closed_job_page_says_so_instead_of_apply(self):
        response = self.client.get(reverse("jobs:detail", args=[self.closed_job.pk]))
        self.assertContains(response, "No longer listed")
        self.assertNotContains(response, 'href="https://x.example.com/closed"')
        open_page = self.client.get(reverse("jobs:detail", args=[self.open_job.pk]))
        self.assertContains(open_page, 'href="https://x.example.com/open"')

    def test_tracker_labels_saved_jobs_that_closed(self):
        SavedJob.objects.create(user=self.user, job=self.closed_job)
        SavedJob.objects.create(user=self.user, job=self.open_job)
        response = self.client.get(reverse("tracker:list"))
        self.assertContains(response, "No longer listed", count=1)


class ImportCompaniesCareersColumnTests(TestCase):
    def run_import(self, text):
        f = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8", newline="")
        f.write(text)
        f.close()
        self.addCleanup(os.remove, f.name)
        out = StringIO()
        call_command("import_companies", f.name, stdout=out)
        return out.getvalue()

    def test_careers_url_column_is_imported(self):
        self.run_import("name,website,careers_url\nAcme Fake,acme.example.com,https://jobs.ashbyhq.com/acmefake\n")
        self.assertEqual(Company.objects.get().careers_url, "https://jobs.ashbyhq.com/acmefake")

    def test_bad_careers_url_is_left_blank_with_a_note(self):
        output = self.run_import("name,website,careers_url\nAcme Fake,acme.example.com,javascript:alert(1)\n")
        self.assertEqual(Company.objects.get().careers_url, "")
        self.assertIn("careers_url 'javascript:alert(1)' is not a web address", output)

    def test_real_startups_file_is_valid(self):
        path = Path(__file__).parent / "data" / "startups.csv"
        out = StringIO()
        call_command("import_companies", str(path), stdout=out)
        self.assertIn("skipped 0", out.getvalue())
        companies = Company.objects.all()
        self.assertGreaterEqual(companies.count(), 5)
        for company in companies:
            self.assertIsNotNone(parse_careers_url(company.careers_url), company.name)
