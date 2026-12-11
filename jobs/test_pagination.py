"""Issue #99: the Jobs page shows 30 jobs at a time (it used to render all 300+, ~0.5 MB of HTML, ~1 s on staging)."""

import re
from datetime import date, timedelta
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from profiles.models import Profile
from tracker.models import SavedJob

from .models import Company, Job
from .views import JOBS_PER_PAGE

User = get_user_model()
PASSWORD = "s3cure-pass-123"
ROW = 'class="job job-row"'


def make_jobs(n, start=0, company_count=None, **fields):
    """n open jobs, newest first by index (job 0 is the newest), spread over companies with logos."""
    companies = [Company.objects.get_or_create(name=f"Startup {i}", defaults={
        "website": f"https://startup{i}.io", "stage": Company.Stage.SEED, "industry": "fintech"})[0]
        for i in range(company_count or n)]
    jobs = [Job(company=companies[i % len(companies)], title=f"Role {start + i:03d}",
                location=fields.get("location", "Boston, MA"), role_type=fields.get("role_type", Job.RoleType.PRODUCT),
                posted_date=date(2026, 12, 1) - timedelta(days=start + i), apply_url=f"https://x.example/{start + i}")
            for i in range(n)]
    return Job.objects.bulk_create(jobs)


class JobsPaginationTests(TestCase):
    url = reverse("jobs:list")

    def titles(self, response):
        return [job.title for job, *_ in response.context["rows"]]

    def link(self, response, rel):
        """The query parameters of the pager's Previous/Next link, as a dict of lists."""
        found = re.search(rf'<a [^>]*rel="{rel}"[^>]*href="([^"]*)"|<a [^>]*href="([^"]*)"[^>]*rel="{rel}"',
                          response.content.decode())
        self.assertIsNotNone(found, f"no {rel} link")
        href = (found.group(1) or found.group(2)).replace("&amp;", "&")
        return parse_qs(urlsplit(href).query)

    def test_thirty_jobs_per_page(self):
        self.assertEqual(JOBS_PER_PAGE, 30)
        make_jobs(65)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.decode().count(ROW), 30)
        self.assertEqual(self.titles(response), [f"Role {i:03d}" for i in range(30)])  # still newest first

    def test_header_still_counts_every_job_not_just_this_page(self):
        make_jobs(65)
        self.assertContains(self.client.get(self.url), "65 open roles · Newest first")
        make_jobs(10, start=100, role_type=Job.RoleType.OPERATIONS)
        self.assertContains(self.client.get(self.url + "?role=product&page=2"), "65 open roles match your filters")

    def test_later_pages_continue_where_the_last_one_stopped(self):
        make_jobs(65)
        self.assertEqual(self.titles(self.client.get(self.url + "?page=2")), [f"Role {i:03d}" for i in range(30, 60)])
        last = self.client.get(self.url + "?page=3")
        self.assertEqual(self.titles(last), [f"Role {i:03d}" for i in range(60, 65)])
        self.assertContains(last, "Showing 61–65 of 65")

    def test_bad_or_out_of_range_page_numbers_never_crash(self):
        make_jobs(35)
        for page, expected_first in [("abc", "Role 000"), ("0", "Role 030"), ("-1", "Role 030"), ("999", "Role 030"),
                                     ("2.5", "Role 000"), ("", "Role 000")]:
            with self.subTest(page=page):
                response = self.client.get(self.url, {"page": page})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.titles(response)[0], expected_first)

    def test_no_pager_when_everything_fits_on_one_page(self):
        make_jobs(JOBS_PER_PAGE)
        response = self.client.get(self.url)
        self.assertEqual(response.content.decode().count(ROW), 30)
        self.assertNotContains(response, 'class="pager"')
        self.assertNotContains(self.client.get(self.url + "?role=vc_investing"), 'class="pager"')  # empty state

    def test_pager_has_numbered_pages_previous_and_next(self):
        make_jobs(95)  # 4 pages
        first = self.client.get(self.url)
        self.assertContains(first, '<nav class="pager" aria-label="More jobs">')
        self.assertContains(first, 'aria-current="page">1</a>')
        self.assertNotContains(first, 'rel="prev"')
        self.assertEqual(self.link(first, "next")["page"], ["2"])
        self.assertContains(first, "Showing 1–30 of 95")
        second = self.client.get(self.url + "?page=2")
        self.assertEqual(self.link(second, "prev")["page"], ["1"])
        self.assertEqual(self.link(second, "next")["page"], ["3"])
        self.assertNotContains(self.client.get(self.url + "?page=4"), 'rel="next"')

    def test_pager_links_keep_search_filters_and_view(self):
        user = User.objects.create_user(email="p@example.com", password=PASSWORD)
        Profile.objects.create(user=user, about="Product in New York", preferred_role_types=["product"])
        self.client.force_login(user)
        make_jobs(70, location="New York, NY")
        query = "?q=role&role=product&role=strategy&stage=seed&industry=fintech&location=new-york&view=all&page=2"
        response = self.client.get(self.url + query)
        self.assertEqual(len(self.titles(response)), 30)
        params = self.link(response, "next")
        self.assertEqual(params, {"q": ["role"], "role": ["product", "strategy"], "stage": ["seed"],
                                  "industry": ["fintech"], "location": ["new-york"], "view": ["all"], "page": ["3"]})

    def test_changing_a_filter_or_tab_starts_again_on_page_one(self):
        user = User.objects.create_user(email="t@example.com", password=PASSWORD)
        Profile.objects.create(user=user, about="Product", preferred_role_types=["product"])
        self.client.force_login(user)
        make_jobs(40)
        html = self.client.get(self.url + "?role=product&page=2").content.decode()
        form = re.search(r'<form method="get"[^>]*id="job-filters".*?</form>', html, re.S).group(0)
        self.assertNotIn('name="page"', form)  # the filter form never carries the page number
        tabs = re.search(r'<nav class="view-tabs".*?</nav>', html, re.S).group(0)
        self.assertNotIn("page=", tabs)
        self.assertIn("role=product", tabs)

    def test_for_you_ranks_every_job_first_then_cuts_the_page(self):
        user = User.objects.create_user(email="f@example.com", password=PASSWORD)
        Profile.objects.create(user=user, about="Strategy at a seed startup", preferred_role_types=["strategy"],
                               preferred_stages=["seed"])  # every job is seed (2 points); only one is strategy too
        self.client.force_login(user)
        make_jobs(40)  # product jobs, newer
        best = make_jobs(1, start=200, role_type=Job.RoleType.STRATEGY)[0]  # the oldest job, but the only match
        page_one = self.client.get(self.url)
        self.assertEqual(page_one.context["view"], "for-you")
        self.assertEqual(page_one.context["rows"][0][0], best)
        self.assertContains(page_one, "1 match")
        self.assertContains(page_one, "41 open roles")
        page_two = self.client.get(self.url + "?page=2")
        self.assertEqual(len(self.titles(page_two)), 11)
        self.assertNotIn(best.title, self.titles(page_two))
        self.assertEqual(self.titles(self.client.get(self.url + "?view=all&page=2"))[-1], best.title)  # newest first

    def test_location_filter_is_paginated_too(self):
        make_jobs(35, location="New York City (Hybrid)")
        make_jobs(20, start=100, location="Austin, TX")
        response = self.client.get(self.url + "?location=new-york&page=2")
        self.assertEqual(self.titles(response), [f"Role {i:03d}" for i in range(30, 35)])
        self.assertContains(response, "35 open roles match your filters")
        self.assertEqual(self.link(response, "prev"), {"location": ["new-york"], "page": ["1"]})

    def test_save_comes_back_to_the_same_page_and_job(self):
        user = User.objects.create_user(email="s@example.com", password=PASSWORD)
        self.client.force_login(user)
        make_jobs(65)
        response = self.client.get(self.url + "?role=product&page=2")
        job = response.context["rows"][5][0]
        back = f"/jobs/?role=product&amp;page=2#job-{job.pk}"
        self.assertContains(response, f'<input type="hidden" name="next" value="{back}">', html=True)
        saved = self.client.post(reverse("tracker:save", args=[job.pk]), {"next": back.replace("&amp;", "&")})
        self.assertRedirects(saved, f"/jobs/?role=product&page=2#job-{job.pk}", fetch_redirect_response=False)
        self.assertTrue(SavedJob.objects.filter(user=user, job=job).exists())

    def test_logged_out_save_leads_to_sign_up_and_back_to_the_same_page(self):
        make_jobs(35)
        self.assertContains(self.client.get(self.url + "?page=2"), 'href="/signup/?next=/jobs/%3Fpage%3D2"')

    def test_logos_load_lazily_in_a_fixed_size_tile(self):
        make_jobs(3)
        html = self.client.get(self.url).content.decode()
        self.assertRegex(html, r'<span class="logo-tile logo-44"')
        img = re.search(r'<img src="https://www\.google\.com/s2/favicons[^>]*>', html)
        self.assertIsNotNone(img)
        for attribute in [' loading="lazy" ', ' width="44" ', ' height="44" ', ' referrerpolicy="no-referrer" ']:
            self.assertIn(attribute, img.group(0))


class JobsPageQueryCountTests(TestCase):
    """The company and saved-job lookups stay batched: the number of queries doesn't grow with the number of jobs."""

    url = reverse("jobs:list")

    def assert_same_queries_for_few_and_many_jobs(self, expected, path=None):
        make_jobs(3, company_count=3)
        with self.assertNumQueries(expected):
            self.client.get(path or self.url)
        make_jobs(90, start=3, company_count=60)
        for page in ["", "?page=2", "?page=3&role=product&location=boston"]:
            with self.subTest(page=page), self.assertNumQueries(expected):
                self.client.get((path or self.url) + page)

    def test_logged_out(self):
        # Locations for the dropdown + industries with open jobs + one jobs query that also loads their companies.
        self.assert_same_queries_for_few_and_many_jobs(3)

    def test_logged_in_with_saved_jobs(self):
        user = User.objects.create_user(email="q@example.com", password=PASSWORD)
        self.client.force_login(user)
        for job in make_jobs(5, start=500):
            SavedJob.objects.create(user=user, job=job)
        # + session, user, search profile and the saved job ids (one query for all of them).
        self.assert_same_queries_for_few_and_many_jobs(7)

    def test_logged_in_for_you_tab(self):
        user = User.objects.create_user(email="r@example.com", password=PASSWORD)
        Profile.objects.create(user=user, about="Product", preferred_role_types=["product"], keywords=["equity"])
        self.client.force_login(user)
        self.assert_same_queries_for_few_and_many_jobs(7)
