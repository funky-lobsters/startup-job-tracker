"""Issue #130: "← All jobs" on a job page returns to the list you came from (same search, filters, view and page)."""

import html as html_lib
import re
from datetime import date, timedelta
from urllib.parse import parse_qs, quote, urlsplit

from django.test import TestCase
from django.urls import reverse

from .models import Company, Job
from .views import JOBS_PER_PAGE, safe_back


def make_job(title, company="Ramp", role_type=Job.RoleType.STRATEGY, posted=date(2026, 11, 10), **extra):
    company, _ = Company.objects.get_or_create(name=company, defaults={"stage": Company.Stage.SEED})
    return Job.objects.create(company=company, title=title, role_type=role_type, posted_date=posted,
                              location=extra.pop("location", "New York, NY"),
                              apply_url="https://example.com/apply", **extra)


def back_link(response):
    """The href of the job page's "← All jobs" link, unescaped."""
    found = re.search(r'<p class="back-link"><a href="([^"]*)">&larr; All jobs</a></p>', response.content.decode())
    return html_lib.unescape(found.group(1))


def job_link(response, job):
    """The href of a job's title link on the Jobs list (or on a job page), unescaped."""
    found = re.search(rf'href="(/jobs/{job.pk}/[^"]*)"', response.content.decode())
    return html_lib.unescape(found.group(1))


class BackToListTests(TestCase):
    list_url = reverse("jobs:list")

    def setUp(self):
        self.job = make_job("Chief of Staff")
        self.detail = reverse("jobs:detail", args=[self.job.pk])

    def test_filtered_and_searched_list_comes_back_with_the_same_parameters_and_the_job(self):
        params = "?q=chief&role=strategy&role=product&location=new-york"
        listing = self.client.get(self.list_url + params)
        link = job_link(listing, self.job)
        self.assertTrue(link.startswith(self.detail + "?back="))

        back = back_link(self.client.get(link))
        parts = urlsplit(back)
        self.assertEqual(parts.path, self.list_url)
        self.assertEqual(parse_qs(parts.query), {"q": ["chief"], "role": ["strategy", "product"], "location": ["new-york"]})
        self.assertEqual(parts.fragment, f"job-{self.job.pk}")

    def test_a_later_page_comes_back_to_that_page(self):
        for i in range(JOBS_PER_PAGE + 5):
            make_job(f"Role {i:03d}", company=f"Startup {i}", posted=date(2026, 12, 1) - timedelta(days=i))
        listing = self.client.get(self.list_url + "?role=strategy&page=2")
        on_page_two = listing.context["rows"][0][0]
        back = back_link(self.client.get(job_link(listing, on_page_two)))
        self.assertEqual(back, f"{self.list_url}?role=strategy&page=2#job-{on_page_two.pk}")

    def test_unfiltered_list_comes_back_to_the_same_job(self):
        back = back_link(self.client.get(job_link(self.client.get(self.list_url), self.job)))
        self.assertEqual(back, f"{self.list_url}#job-{self.job.pk}")

    def test_opened_directly_goes_to_the_jobs_list(self):
        self.assertEqual(back_link(self.client.get(self.detail)), self.list_url)
        self.assertEqual(back_link(self.client.get(self.detail + "?back=")), self.list_url)

    def test_other_sites_other_pages_and_scripts_fall_back_to_the_jobs_list(self):
        for bad in ["https://evil.com", "https://evil.com/jobs/", "//evil.com", "//evil.com/jobs/", "/admin/",
                    "javascript:alert(1)", "JavaScript:alert(1)//jobs/", "/jobs/../admin/", "/\\evil.com",
                    "\\\\evil.com/jobs/", "http:/jobs/", "/jobs/5/", "jobs/", "/jobs/" + "x" * 3000]:
            with self.subTest(back=bad):
                response = self.client.get(self.detail, {"back": bad})
                self.assertEqual(back_link(response), self.list_url)
                self.assertEqual(response.context["back"], "")  # so links to other jobs don't pass it on either
                self.assertEqual(safe_back(bad), "")

    def test_back_is_carried_through_similar_roles_and_more_at_the_company(self):
        similar = make_job("Head of Strategy", company="Brex")
        same_company = make_job("Finance Lead", company="Ramp", role_type=Job.RoleType.OPERATIONS)
        back = "/jobs/?q=chief&role=strategy"
        page = self.client.get(self.detail, {"back": back})
        for other in (similar, same_company):
            with self.subTest(job=other.title):
                link = job_link(page, other)
                self.assertEqual(link, f"/jobs/{other.pk}/?back={quote(back, safe='')}")
                self.assertEqual(back_link(self.client.get(link)), f"{back}#job-{other.pk}")

    def test_without_back_links_to_other_jobs_stay_plain(self):
        similar = make_job("Head of Strategy", company="Brex")
        self.assertIn(f'href="/jobs/{similar.pk}/"', self.client.get(self.detail).content.decode())

    def test_the_value_is_escaped_in_the_page(self):
        sneaky = '/jobs/?q="><script>alert(1)</script>&role=strategy'
        response = self.client.get(self.detail, {"back": sneaky})
        content = response.content.decode()
        self.assertNotIn("<script>alert(1)", content)
        self.assertNotIn('"><script', content)
        back = back_link(response)
        self.assertEqual(urlsplit(back).path, self.list_url)
        self.assertEqual(parse_qs(urlsplit(back).query), {"q": ['"><script>alert(1)</script>'], "role": ["strategy"]})

    def test_quotes_and_ampersands_survive_the_round_trip(self):
        listing = self.client.get(self.list_url, {"q": "chief  of", "role": ["strategy", 'odd "one" & co']})
        back = back_link(self.client.get(job_link(listing, self.job)))
        self.assertEqual(parse_qs(urlsplit(back).query), {"q": ["chief  of"], "role": ["strategy", 'odd "one" & co']})
