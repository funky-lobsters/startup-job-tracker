"""Final UX check before Sprint 4 (Dec 11): a clean Location dropdown, one short password hint on sign up, and the
posting date said once on a job's page. (Stage ranking and the green match tags are tested in profiles/tests.py.)"""

from datetime import date, timedelta

from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from .locations import dropdown_options, place_options
from .models import Company, Job


class DropdownOptionsTests(SimpleTestCase):
    def options(self, counts, selected=""):
        return [label for _, label, _ in dropdown_options(place_options(counts), selected=selected)]

    def test_countries_codes_and_tiny_places_are_left_out(self):
        counts = {"New York, NY": 10, "Boston, MA": 3, "United States": 6, "US": 2, "U.S.A": 1, "DL, IN": 3,
                  "North America": 4, "Orange, CA": 1, "Sandy, UT": 2, "Remote": 1}
        self.assertEqual(self.options(counts), ["New York", "Boston", "Remote"])

    def test_the_selected_place_stays_even_if_small(self):
        counts = {"New York, NY": 10, "Orange, CA": 1}
        self.assertIn("Orange", self.options(counts, selected="orange"))


class JobsPageDropdownTests(TestCase):
    def test_jobs_page_offers_only_clean_places_but_old_links_still_filter(self):
        co = Company.objects.create(name="Acme")
        for i, place in enumerate(["New York, NY"] * 3 + ["Orange, CA"]):
            Job.objects.create(company=co, title=f"Job {i}", location=place, posted_date=date(2026, 12, 1),
                               apply_url=f"https://x.example/{i}")
        response = self.client.get(reverse("jobs:list"))
        self.assertContains(response, "New York (3)")
        self.assertNotContains(response, "Orange (1)")
        filtered = self.client.get(reverse("jobs:list") + "?location=orange")  # a link from before still works
        self.assertEqual([job.title for job, *_ in filtered.context["rows"]], ["Job 3"])


class SignUpHintTests(TestCase):
    def test_one_short_password_hint_instead_of_four_rules(self):
        response = self.client.get(reverse("signup"))
        self.assertContains(response, "At least 8 characters, not a common password.")
        self.assertContains(response, "Confirm password")
        self.assertNotContains(response, "too similar to your other personal information")

    def test_the_rules_still_apply(self):
        response = self.client.post(reverse("signup"), {
            "email": "short@example.com", "password1": "abc", "password2": "abc"})
        self.assertEqual(response.status_code, 200)  # form shown again with an error, no account
        self.assertContains(response, "too short")


class PostedDateTests(TestCase):
    def setUp(self):
        self.co = Company.objects.create(name="Acme")

    def job(self, day):
        return Job.objects.create(company=self.co, title="Ops", location="Remote", posted_date=day,
                                  apply_url="https://x.example/ops")

    def test_old_posting_says_the_date_once(self):
        today = timezone.localdate()
        day = today - timedelta(days=60)
        page = self.client.get(reverse("jobs:detail", args=[self.job(day).pk])).content.decode()
        posted = page.split('class="job-posted"')[1].split("</p>")[0]
        self.assertNotIn(" · ", posted)

    def test_recent_posting_adds_the_full_date(self):
        day = timezone.localdate() - timedelta(days=3)
        page = self.client.get(reverse("jobs:detail", args=[self.job(day).pk])).content.decode()
        posted = page.split('class="job-posted"')[1].split("</p>")[0]
        self.assertIn("3 days ago", posted)
        self.assertIn(f" · {day:%b} {day.day}, {day.year}", posted)
