import importlib
import os
from datetime import date
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from .models import Company, Job

User = get_user_model()
PASSWORD = "s3cure-pass-123"


def make_job(title, company="Lanternfish Labs", posted=date(2026, 11, 10), **extra):
    company, _ = Company.objects.get_or_create(name=company, defaults={"stage": Company.Stage.SEED})
    fields = {
        "location": "New York, NY",
        "role_type": Job.RoleType.PRODUCT,
        "apply_url": "https://lanternfish-labs.example.com/careers/pm",
        **extra,
    }
    return Job.objects.create(company=company, title=title, posted_date=posted, **fields)


class JobListTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="seeker@example.com", password=PASSWORD)
        self.url = reverse("jobs:list")

    def test_url_is_jobs(self):
        self.assertEqual(self.url, "/jobs/")

    def test_logged_out_visitor_can_browse_jobs(self):
        # Public since #71: logged-out visitors see the list; Save leads to sign up and comes back here.
        job = make_job("Founding Product Manager")
        response = self.client.get(self.url + "?role=product")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Founding Product Manager")
        self.assertContains(response, f'href="{reverse("signup")}?next=/jobs/%3Frole%3Dproduct"')
        self.assertNotContains(response, f'action="{reverse("tracker:save", args=[job.pk])}"')

    def test_logged_in_user_sees_every_job_with_its_details(self):
        make_job("Founding Product Manager", location="Remote", role_type=Job.RoleType.PRODUCT)
        make_job("Investment Associate", company="Tidewater Ventures", role_type=Job.RoleType.VC_INVESTING)
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        for text in ["Founding Product Manager", "Lanternfish Labs", "Remote", "Product",
                     "Investment Associate", "Tidewater Ventures", "VC / Investing", "Nov 10, 2026"]:
            self.assertContains(response, text)
        self.assertNotContains(response, "No jobs yet")

    def test_jobs_are_newest_first(self):
        make_job("Older role", posted=date(2026, 11, 1))
        make_job("Newest role", posted=date(2026, 11, 12))
        make_job("Middle role", posted=date(2026, 11, 5))
        self.client.force_login(self.user)
        titles = [job.title for job in self.client.get(self.url).context["jobs"]]
        self.assertEqual(titles, ["Newest role", "Middle role", "Older role"])

    def test_apply_is_on_the_job_page_not_the_list(self):
        # Design 2a (#75): rows have only Save; "Apply on company site" lives on the job page.
        job = make_job("Founding Product Manager", apply_url="https://lanternfish-labs.example.com/careers/pm")
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(self.url), "https://lanternfish-labs.example.com/careers/pm")
        detail = self.client.get(reverse("jobs:detail", args=[job.pk]))
        self.assertContains(detail, 'href="https://lanternfish-labs.example.com/careers/pm" target="_blank"')

    def test_each_job_title_links_to_its_detail_page(self):
        job = make_job("Founding Product Manager")
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertRegex(response.content.decode(), rf'<a [^>]*href="/jobs/{job.pk}/\?back=[^"]*">Founding Product Manager</a>')

    def test_empty_state(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertContains(response, "No jobs yet")
        self.assertNotContains(response, 'class="job"')

    def test_jobs_link_in_navigation_when_logged_in(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("home"))
        self.assertRegex(response.content.decode(), r'href="/jobs/"[^>]*>.*?Jobs</a>')

    def test_list_uses_a_fixed_number_of_queries(self):
        for i in range(5):
            make_job(f"Role {i}", company=f"Company {i}")
        self.client.force_login(self.user)
        # Session + user + locations for the filter dropdown + industries with open jobs + my search profile
        # (personalised board) + my saved job ids (#28) + one jobs query that also loads companies.
        with self.assertNumQueries(7):
            self.client.get(self.url)


class JobFilterTests(TestCase):
    """Issue #26: filter /jobs/ by role type, location and company stage."""

    def setUp(self):
        self.user = User.objects.create_user(email="seeker@example.com", password=PASSWORD)
        self.client.force_login(self.user)
        Company.objects.create(name="Seedling AI", stage=Company.Stage.SEED)
        Company.objects.create(name="Bigco Robotics", stage=Company.Stage.SERIES_B_PLUS)
        make_job("Seed PM in NYC", company="Seedling AI", location="New York, NY",
                 role_type=Job.RoleType.PRODUCT)
        make_job("Seed Ops in Boston", company="Seedling AI", location="Boston, MA",
                 role_type=Job.RoleType.OPERATIONS)
        make_job("Late PM in Boston", company="Bigco Robotics", location="Boston, MA",
                 role_type=Job.RoleType.PRODUCT)

    def titles(self, query):
        response = self.client.get("/jobs/" + query)
        self.assertEqual(response.status_code, 200)
        return sorted(job.title for job in response.context["jobs"])

    def test_page_has_role_and_stage_chips_and_a_location_dropdown(self):
        # #76: Role and Stage are chips (checkboxes, so several can be picked); Location stays a dropdown.
        response = self.client.get("/jobs/")
        for value, label in [("product", "Product"), ("operations", "Operations"), ("strategy", "Strategy"),
                             ("vc_investing", "VC / Investing"), ("other", "Other")]:
            self.assertContains(response, f'<input type="checkbox" name="role" value="{value}">{label}</label>')
        for value, label in [("pre_seed", "Pre-seed"), ("seed", "Seed"), ("series_a", "Series A"),
                             ("series_b_plus", "Series B+")]:
            self.assertContains(response, f'<input type="checkbox" name="stage" value="{value}">{label}</label>')
        self.assertContains(response, '<select name="location">')
        # Places, not raw job-board text (#117): "New York, NY" is listed as "New York", with its job count.
        self.assertContains(response, '<option value="new-york">New York (1)</option>', html=True)
        self.assertContains(response, '<option value="boston">Boston (2)</option>', html=True)

    def test_no_filters_shows_every_job_and_no_clear_link(self):
        response = self.client.get("/jobs/")
        self.assertEqual(len(response.context["jobs"]), 3)
        self.assertNotContains(response, "Clear filters")

    def test_filter_by_role_only(self):
        self.assertEqual(self.titles("?role=product"), ["Late PM in Boston", "Seed PM in NYC"])

    def test_filter_by_location_only(self):
        self.assertEqual(self.titles("?location=Boston%2C+MA"), ["Late PM in Boston", "Seed Ops in Boston"])

    def test_filter_by_stage_only(self):
        self.assertEqual(self.titles("?stage=seed"), ["Seed Ops in Boston", "Seed PM in NYC"])

    def test_two_filters_combined(self):
        self.assertEqual(self.titles("?role=product&stage=seed"), ["Seed PM in NYC"])
        self.assertEqual(self.titles("?location=Boston%2C+MA&stage=series_b_plus"), ["Late PM in Boston"])

    def test_all_three_filters_combined(self):
        self.assertEqual(self.titles("?role=operations&location=Boston%2C+MA&stage=seed"),
                         ["Seed Ops in Boston"])

    def test_chosen_filters_stay_selected_so_the_url_can_be_shared(self):
        response = self.client.get("/jobs/?role=product&stage=seed&location=Boston%2C+MA")
        self.assertContains(response, 'name="role" value="product" checked>')
        self.assertContains(response, 'name="role" value="operations">')
        self.assertContains(response, 'name="stage" value="seed" checked>')
        # An old link with the raw text still works and selects the matching place (#117).
        self.assertContains(response, '<option value="boston" selected>Boston (2)</option>', html=True)
        self.assertContains(response, '<form method="get" action="/jobs/" id="job-filters"')

    def test_clear_filters_link_goes_back_to_the_full_list(self):
        response = self.client.get("/jobs/?role=product")
        self.assertContains(response, '<a href="/jobs/" id="clear-filters" class="filter-clear">Clear filters</a>', html=True)

    def test_no_results_message(self):
        response = self.client.get("/jobs/?role=vc_investing")
        self.assertContains(response, "No jobs match these filters")
        self.assertNotContains(response, 'class="job"')
        self.assertNotContains(response, "No jobs yet")

    def test_unknown_filter_values_are_ignored(self):
        self.assertEqual(len(self.titles("?role=astronaut&stage=ipo&location=Mars")), 3)


class JobDetailTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="seeker@example.com", password=PASSWORD)
        self.job = make_job(
            "Founding Product Manager",
            location="Remote",
            role_type=Job.RoleType.PRODUCT,
            posted=date(2026, 11, 10),
            apply_url="https://lanternfish-labs.example.com/careers/pm",
        )
        self.url = reverse("jobs:detail", args=[self.job.pk])

    def test_url_is_jobs_slash_id(self):
        self.assertEqual(self.url, f"/jobs/{self.job.pk}/")

    def test_logged_out_visitor_can_read_a_job(self):
        response = self.client.get(self.url)  # public since #71
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.job.title)

    def test_shows_every_detail_of_the_job(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<h1>Founding Product Manager</h1>", html=True)
        for text in ["Lanternfish Labs", "Remote", "Product", "Seed", "Nov 10, 2026"]:
            self.assertContains(response, text)

    def test_company_name_links_to_company_page(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertContains(
            response,
            f'<p class="company-name"><a href="/companies/{self.job.company_id}/">Lanternfish Labs</a></p>',
            html=True,
        )

    def test_company_description_and_website_shown_when_present(self):
        Company.objects.filter(pk=self.job.company_id).update(
            description="We build tools for fishing fleets.", website="https://lanternfish-labs.example.com",
        )
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertContains(response, "We build tools for fishing fleets.")
        # The company box links to the website by its address, e.g. "lanternfish-labs.example.com".
        self.assertContains(
            response,
            '<a class="link-accent" href="https://lanternfish-labs.example.com" target="_blank" rel="noopener noreferrer">'
            'lanternfish-labs.example.com</a>',
            html=True,
        )

    def test_missing_company_stage_says_not_listed(self):
        Company.objects.filter(pk=self.job.company_id).update(stage="")
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertContains(response, "Not listed")

    def test_apply_button_opens_original_posting_in_new_tab(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        # "Apply now" at the top of the page (laptops) and in the bar above the tab bar (phones).
        self.assertContains(
            response,
            '<a class="button-primary apply-button" href="https://lanternfish-labs.example.com/careers/pm" '
            'target="_blank" rel="noopener noreferrer">Apply now',
        )
        self.assertContains(response, 'href="https://lanternfish-labs.example.com/careers/pm" target="_blank"', count=2)

    def test_unknown_job_shows_not_found(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("jobs:detail", args=[self.job.pk + 999]))
        self.assertEqual(response.status_code, 404)

    def test_page_has_link_back_to_all_jobs(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertContains(response, f'href="{reverse("jobs:list")}"')

    def test_detail_uses_a_fixed_number_of_queries(self):
        self.client.force_login(self.user)
        # Session + user + the job and its company + which jobs I saved (Save button) + 3 more jobs at the company
        # + similar roles elsewhere (both fixed, never one per job) + my search profile (for "Matches your search").
        with self.assertNumQueries(7):
            self.client.get(self.url)


class CompanyPageTests(TestCase):
    """Issue #27: company list and company profile pages."""

    def setUp(self):
        self.user = User.objects.create_user(email="seeker@example.com", password=PASSWORD)
        self.zeta = Company.objects.create(
            name="Zeta Health", stage=Company.Stage.SERIES_A, location="Boston, MA",
            website="https://zeta-health.example.com", description="Care navigation for clinics. " * 10,
        )
        self.acme = Company.objects.create(name="Acme Climate", stage=Company.Stage.PRE_SEED)
        self.empty = Company.objects.create(name="Mango Fintech")
        make_job("Chief of Staff", company="Zeta Health", posted=date(2026, 11, 1))
        make_job("Product Lead", company="Zeta Health", posted=date(2026, 11, 12))
        make_job("Founding Ops", company="Acme Climate")

    def test_urls(self):
        self.assertEqual(reverse("jobs:company_list"), "/companies/")
        self.assertEqual(reverse("jobs:company_detail", args=[self.zeta.pk]), f"/companies/{self.zeta.pk}/")

    def test_logged_out_visitor_can_see_companies(self):
        for url in ["/companies/", f"/companies/{self.zeta.pk}/"]:  # public since #71
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            self.assertContains(response, "Zeta Health")

    def test_list_shows_every_company_sorted_by_name_with_stage_and_job_count(self):
        self.client.force_login(self.user)
        response = self.client.get("/companies/")
        self.assertEqual([c.name for c in response.context["companies"]],
                         ["Acme Climate", "Mango Fintech", "Zeta Health"])
        for text in ["Series A", "2 open jobs", "Pre-seed", "1 open job", "Stage not listed", "0 open jobs",
                     "Care navigation for clinics."]:
            self.assertContains(response, text)
        self.assertContains(response, f'<a href="/companies/{self.zeta.pk}/">Zeta Health</a>', html=True)

    def test_list_description_is_shortened_to_one_line(self):
        self.client.force_login(self.user)
        response = self.client.get("/companies/")
        self.assertNotContains(response, self.zeta.description.strip())
        self.assertContains(response, "…")

    def test_list_uses_a_fixed_number_of_queries(self):
        for i in range(5):
            make_job(f"Role {i}", company=f"Extra Co {i}")
        self.client.force_login(self.user)
        # Session + user + industries for the chips + one query for companies with their job counts + the total
        # + how many jobs I saved (the "Saved jobs" menu badge).
        with self.assertNumQueries(6):
            self.client.get("/companies/")

    def test_detail_shows_company_info_and_its_jobs_newest_first(self):
        self.client.force_login(self.user)
        response = self.client.get(f"/companies/{self.zeta.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<h1>Zeta Health</h1>", html=True)
        for text in ["Care navigation for clinics.", "Series A", "Boston, MA", "Open jobs (2)"]:
            self.assertContains(response, text)
        # #78: the website shows as its address ("zeta-health.example.com"), in the facts and in the banner.
        self.assertContains(
            response,
            '<a class="link-accent" href="https://zeta-health.example.com" target="_blank" rel="noopener noreferrer">'
            'zeta-health.example.com</a>',
            html=True,
        )
        self.assertEqual([j.title for j in response.context["jobs"]], ["Product Lead", "Chief of Staff"])
        self.assertNotContains(response, "Founding Ops")  # another company's job

    def test_detail_with_missing_details_and_no_jobs(self):
        self.client.force_login(self.user)
        response = self.client.get(f"/companies/{self.empty.pk}/")
        self.assertContains(response, "Not listed")
        self.assertContains(response, "No open jobs at Mango Fintech right now.")

    def test_unknown_company_shows_not_found(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get("/companies/99999/").status_code, 404)

    def test_jobs_list_links_each_company_name_to_its_page(self):
        self.client.force_login(self.user)
        response = self.client.get("/jobs/")
        html = response.content.decode()
        self.assertEqual(html.count(f'href="/companies/{self.zeta.pk}/">Zeta Health</a>'), 2)
        self.assertEqual(html.count(f'href="/companies/{self.acme.pk}/">Acme Climate</a>'), 1)

    def test_companies_link_in_navigation(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("home"))
        self.assertRegex(response.content.decode(), r'href="/companies/"[^>]*>.*?Companies</a>')


class DemoJobsSeedTests(TestCase):
    """Issue #90: the fake demo companies are no longer loaded on staging and production, only when asked for."""

    ENV = {"GRADER_ADMIN_PASSWORD": "admin-test-pass-123", "GRADER_MEMBER_PASSWORD": "member-pass-456"}

    @patch.dict(os.environ, ENV)
    def test_seed_adds_no_demo_companies_by_default(self):
        for _ in range(2):
            call_command("seed", stdout=StringIO(), stderr=StringIO())
        self.assertEqual(Company.objects.count(), 0)
        self.assertEqual(Job.objects.count(), 0)

    @override_settings(SEED_DEMO_DATA=True)
    @patch.dict(os.environ, ENV)
    def test_seed_adds_demo_companies_and_jobs_without_duplicates_when_turned_on(self):
        for _ in range(3):
            call_command("seed", stdout=StringIO(), stderr=StringIO())
        self.assertEqual(Company.objects.count(), 10)
        self.assertEqual(Job.objects.count(), 20)
        self.assertTrue(all(job.apply_url.startswith("https://") and ".example.com/" in job.apply_url
                            for job in Job.objects.all()))

    @override_settings(SEED_DEMO_DATA=True)
    @patch.dict(os.environ, {}, clear=True)
    def test_demo_jobs_load_even_without_grader_passwords_when_turned_on(self):
        call_command("seed", stdout=StringIO(), stderr=StringIO())
        self.assertEqual(Job.objects.count(), 20)


class RemoveDemoCompaniesMigrationTests(TestCase):
    """Issue #90: the data migration deletes the 10 fake companies already in a database, and nothing else."""

    def run_removal(self):
        from django.apps import apps
        migration = importlib.import_module("jobs.migrations.0011_remove_demo_companies")
        migration.remove_demo_companies(apps, None)

    def test_removes_demo_companies_their_jobs_saved_jobs_and_picks_but_keeps_real_ones(self):
        from jobs.demo_data import load_demo_jobs
        from recommendations.models import RecommendationSet, SavedRecommendation
        from tracker.models import SavedJob

        load_demo_jobs()
        real = Company.objects.create(name="Ramp", website="https://ramp.com")
        real_job = Job.objects.create(company=real, title="Strategy Associate", posted_date=date(2026, 12, 1),
                                      apply_url="https://jobs.ashbyhq.com/ramp/1")
        user = User.objects.create_user(email="saver@example.com", password=PASSWORD)
        demo_job = Job.objects.get(title="Founding Product Manager")
        SavedJob.objects.create(user=user, job=demo_job)
        SavedJob.objects.create(user=user, job=real_job)
        picks = RecommendationSet.objects.create(user=user)
        SavedRecommendation.objects.create(recommendation_set=picks, job=demo_job, reason="Fits", rank=1)
        SavedRecommendation.objects.create(recommendation_set=picks, job=real_job, reason="Fits", rank=2)

        self.run_removal()
        self.run_removal()  # running it again changes nothing

        self.assertFalse(Company.objects.filter(website__contains=".example.com").exists())
        self.assertEqual(set(Company.objects.values_list("name", flat=True)), {"Ramp"})
        self.assertEqual(list(Job.objects.all()), [real_job])
        self.assertEqual([s.job for s in SavedJob.objects.all()], [real_job])
        self.assertEqual([r.job for r in SavedRecommendation.objects.all()], [real_job])

    def test_keeps_a_company_with_a_demo_name_but_a_real_website(self):
        # Only the made-up example.com website marks a company as fake, so a real namesake keeps its jobs.
        Company.objects.create(name="Kestrel Mobility", website="https://kestrel.com")
        self.run_removal()
        self.assertTrue(Company.objects.filter(name="Kestrel Mobility").exists())


class FilterHeadingTests(TestCase):
    """Wording fix flagged in the review of PR #57: "1 open role matches", "2 open roles match"."""

    def setUp(self):
        self.user = User.objects.create_user(email="seeker@example.com", password=PASSWORD)
        self.client.force_login(self.user)

    def test_one_match(self):
        make_job("Product Manager")
        response = self.client.get(reverse("jobs:list"), {"role": "product"})
        self.assertContains(response, "1 open role matches your filters")

    def test_several_matches(self):
        make_job("Product Manager")
        make_job("Product Lead")
        response = self.client.get(reverse("jobs:list"), {"role": "product"})
        self.assertContains(response, "2 open roles match your filters")


class CompanyLogoTests(TestCase):
    """Issue #72: a logo for every company, from a stored address or the website's icon. No downloads, no files."""

    def test_domain_drops_scheme_www_and_path(self):
        self.assertEqual(Company(name="A", website="https://www.Ramp.com/about").domain, "ramp.com")
        self.assertEqual(Company(name="B", website="http://linear.app").domain, "linear.app")
        self.assertEqual(Company(name="C", website="").domain, "")

    def test_logo_comes_from_website_icon_when_no_address_is_set(self):
        company = Company(name="Ramp", website="https://ramp.com")
        self.assertEqual(company.logo_src, "https://www.google.com/s2/favicons?domain=ramp.com&sz=128")

    def test_logo_address_wins_over_website_icon(self):
        company = Company(name="Ramp", website="https://ramp.com", logo_url="https://cdn.example.com/ramp.png")
        self.assertEqual(company.logo_src, "https://cdn.example.com/ramp.png")

    def test_demo_companies_with_made_up_websites_get_a_letter_not_an_icon(self):
        self.assertEqual(Company(name="Acme", website="https://acme.example.com").logo_src, "")

    def test_no_website_and_no_address_shows_first_letter_only(self):
        company = Company.objects.create(name="mango fintech")
        self.assertEqual(company.logo_src, "")
        self.assertEqual(company.initial, "M")
        make_job("Analyst", company="mango fintech")
        html = self.client.get(reverse("jobs:list")).content.decode()
        self.assertIn('<span class="logo-initial">M</span>', html)
        self.assertNotIn("favicons?domain=", html)

    def test_letter_tile_uses_the_house_colour(self):
        # #96: with no usable logo the tile shows the initial on the house colour, not a plain white tile.
        tinted = Company(name="Ramp", brand_tint="#F1F7C9")
        self.assertEqual(tinted.initial_tint, "#F1F7C9")
        make_job("Analyst", company="Ramp")
        Company.objects.filter(name="Ramp").update(brand_tint="#F1F7C9")
        html = self.client.get(reverse("jobs:list")).content.decode()
        self.assertIn('class="logo-tile logo-44" style="--initial-tint: #F1F7C9"', html)

    def test_company_without_house_colour_gets_its_own_light_colour_from_its_name(self):
        from .tints import INK, MIN_CONTRAST, contrast_ratio

        watershed, linear = Company(name="Watershed"), Company(name="Linear")
        self.assertRegex(watershed.initial_tint, r"^#[0-9A-F]{6}$")
        self.assertEqual(watershed.initial_tint, Company(name="Watershed").initial_tint)  # same every time
        self.assertNotEqual(watershed.initial_tint, linear.initial_tint)
        for company in [watershed, linear, Company(name="Acme"), Company(name="Zed")]:
            self.assertGreaterEqual(contrast_ratio(company.initial_tint, INK), MIN_CONTRAST)  # black letter stays readable
        self.assertEqual(watershed.tint, "#F4F6F9")  # the logo area around it keeps the neutral grey

    def test_logos_show_on_home_job_list_job_page_and_company_pages(self):
        job = make_job("Product Manager", company="Ramp")
        Company.objects.filter(name="Ramp").update(website="https://ramp.com")
        icon = "https://www.google.com/s2/favicons?domain=ramp.com&amp;sz=128"
        self.client.force_login(User.objects.create_user(email="logos@example.com", password=PASSWORD))
        for url in [reverse("home"), reverse("jobs:list"), reverse("jobs:detail", args=[job.pk]),
                    reverse("jobs:company_list"), reverse("jobs:company_detail", args=[job.company.pk])]:
            self.assertContains(self.client.get(url), f'src="{icon}"', msg_prefix=url)

    def test_logo_address_can_be_edited_in_admin(self):
        from django.contrib import admin

        self.assertIn("logo_url", admin.site._registry[Company].get_fields(None))


def png_bytes(colours, size=(64, 64), mode="RGBA"):
    """A test logo: vertical stripes of the given colours (RGBA tuples), as PNG bytes. No downloads."""
    import io

    from PIL import Image

    image = Image.new(mode, size, (255, 255, 255, 0))
    width = size[0] // len(colours)
    for i, colour in enumerate(colours):
        for x in range(i * width, (i + 1) * width):
            for y in range(size[1]):
                image.putpixel((x, y), colour)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


class HouseColourTests(TestCase):
    """Issue #73: each company's light tint, picked from its logo's pixels. Logo downloads are always mocked."""

    def test_colourful_logo_gives_a_light_tint_of_the_same_colour(self):
        from .tints import INK, contrast_ratio, hex_to_rgb, tint_from_image_bytes

        tint = tint_from_image_bytes(png_bytes([(220, 30, 30, 255), (255, 255, 255, 255)]))  # red logo, white background
        r, g, b = hex_to_rgb(tint)
        self.assertTrue(r > g and r > b, tint)        # still reddish
        self.assertTrue(min(r, g, b) > 200, tint)     # but very light
        self.assertGreaterEqual(contrast_ratio(tint, INK), 4.5)

    def test_blue_logo_gives_a_bluish_tint(self):
        from .tints import hex_to_rgb, tint_from_image_bytes

        r, g, b = hex_to_rgb(tint_from_image_bytes(png_bytes([(20, 80, 220, 255)])))
        self.assertTrue(b > r and b > g)

    def test_black_logo_gives_a_light_grey(self):
        from .tints import tint_from_image_bytes

        tint = tint_from_image_bytes(png_bytes([(0, 0, 0, 255), (60, 60, 60, 255), (255, 255, 255, 255)]))
        r, g, b = (int(tint[i:i + 2], 16) for i in (1, 3, 5))
        self.assertLessEqual(max(r, g, b) - min(r, g, b), 4)  # grey
        self.assertGreater(r, 225)

    def test_every_tint_keeps_black_text_readable(self):
        from .tints import INK, contrast_ratio, tint_from_image_bytes

        for colour in [(255, 230, 0, 255), (0, 160, 80, 255), (120, 0, 200, 255), (255, 120, 0, 255), (0, 0, 120, 255)]:
            tint = tint_from_image_bytes(png_bytes([colour]))
            self.assertGreaterEqual(contrast_ratio(tint, INK), 4.5, (colour, tint))

    def test_unusable_images_are_refused(self):
        from .tints import TintError, tint_from_image_bytes

        with self.assertRaises(TintError):
            tint_from_image_bytes(b"not an image")
        with self.assertRaises(TintError):
            tint_from_image_bytes(png_bytes([(220, 30, 30, 255)], size=(16, 16)))  # Google's tiny placeholder size
        with self.assertRaises(TintError):
            tint_from_image_bytes(png_bytes([(0, 0, 0, 0)]))  # fully see-through

    def test_giant_images_are_refused_before_decoding(self):
        # A tiny file can unpack into a huge image (a "decompression bomb"); it must be refused, not decoded.
        from .tints import TintError, tint_from_image_bytes

        giant = png_bytes([(220, 30, 30, 255)], size=(5000, 40), mode="RGBA")
        with self.assertRaises(TintError):
            tint_from_image_bytes(giant)

    def test_unexpected_error_while_reading_skips_only_that_company(self):
        bomb = self.make_company("Bomb")
        fine = self.make_company("Fine")

        def fake_tint(data):
            if data == b"bomb":
                raise MemoryError("pretend Pillow ran out of memory")
            return "#E6EFFC"

        with patch("jobs.tints.fetch_image", side_effect=lambda url: b"bomb" if "bomb" in url else b"ok"), \
                patch("jobs.tints.tint_from_image_bytes", side_effect=fake_tint):
            call_command("pick_brand_tints", stdout=StringIO())
        bomb.refresh_from_db(); fine.refresh_from_db()
        self.assertEqual(bomb.brand_tint, "")
        self.assertEqual(fine.brand_tint, "#E6EFFC")

    def make_company(self, name, **extra):
        return Company.objects.create(name=name, website=f"https://{name.lower()}.com", **extra)

    def test_command_fills_empty_tints_and_keeps_hand_picked_ones(self):
        red = self.make_company("Redco")
        mine = self.make_company("Handpicked", brand_tint="#F1F7C9")
        with patch("jobs.tints.fetch_image", return_value=png_bytes([(220, 30, 30, 255)])) as fetch:
            call_command("pick_brand_tints", stdout=StringIO())
        red.refresh_from_db(); mine.refresh_from_db()
        self.assertRegex(red.brand_tint, r"^#[0-9A-F]{6}$")
        self.assertEqual(mine.brand_tint, "#F1F7C9")  # never overwritten
        fetch.assert_called_once_with("https://www.google.com/s2/favicons?domain=redco.com&sz=128")

    def test_one_broken_logo_does_not_stop_the_others(self):
        broken = self.make_company("Broken")
        fine = self.make_company("Fine")

        def fake_fetch(url):
            if "broken" in url:
                raise TimeoutError("slow site")
            return png_bytes([(20, 80, 220, 255)])

        out = StringIO()
        with patch("jobs.tints.fetch_image", side_effect=fake_fetch):
            call_command("pick_brand_tints", stdout=out)
        broken.refresh_from_db(); fine.refresh_from_db()
        self.assertEqual(broken.brand_tint, "")   # tried again next time
        self.assertEqual(broken.tint, "#F4F6F9")  # meanwhile shows the neutral grey
        self.assertNotEqual(fine.brand_tint, "")
        self.assertIn("1 picked, 1 without a usable logo", out.getvalue())

    def test_company_without_website_is_skipped_without_a_download(self):
        Company.objects.create(name="Nowebsite")
        with patch("jobs.tints.fetch_image") as fetch:
            call_command("pick_brand_tints", stdout=StringIO())
        fetch.assert_not_called()

    def test_tint_must_be_a_hex_colour(self):
        from django.core.exceptions import ValidationError

        company = Company(name="Bad", brand_tint="red; background:url(x)")
        with self.assertRaises(ValidationError):
            company.full_clean()

    def test_pages_paint_the_logo_area_in_the_house_colour(self):
        job = make_job("Product Manager", company="Tinted Co")
        Company.objects.filter(name="Tinted Co").update(brand_tint="#E6EFFC")
        for url in [reverse("jobs:list"), reverse("jobs:detail", args=[job.pk]),
                    reverse("jobs:company_list"), reverse("jobs:company_detail", args=[job.company.pk])]:
            self.assertContains(self.client.get(url), 'style="--tint: #E6EFFC"', msg_prefix=url)

    def test_seed_picks_house_colours_after_the_import(self):
        with patch("accounts.management.commands.seed.call_command") as called:
            with self.settings(SEED_IMPORTS_REAL_JOBS=True):
                call_command("seed", stdout=StringIO(), stderr=StringIO())
        names = [c.args[0] for c in called.call_args_list]
        self.assertEqual(names[-1], "pick_brand_tints")


class JobListDesignTests(TestCase):
    """Issue #75: New York photo, one job per row with house colour, tags, date and Save."""

    def test_row_shows_logo_block_title_company_tags_date_and_save(self):
        job = make_job("Chief of Staff", company="Ramp", role_type=Job.RoleType.STRATEGY, location="New York, NY",
                       posted=date(2026, 11, 10))
        Company.objects.filter(name="Ramp").update(
            brand_tint="#F1F7C9", description="Finance automation for businesses", stage=Company.Stage.SERIES_B_PLUS)
        html = self.client.get(reverse("jobs:list")).content.decode()
        self.assertIn('class="job job-row"', html)
        self.assertIn('style="--tint: #F1F7C9"', html)
        self.assertIn("Finance automation for businesses", html)
        for tag in ["Series B+", "Strategy"]:
            self.assertIn(f'<span class="tag">{tag}</span>', html)
        # A long location is cut short with "…" on laptops, so the full text is also on hover (review of #86).
        self.assertIn('<span class="tag" title="New York, NY">New York, NY</span>', html)
        self.assertIn('datetime="2026-11-10"', html)
        self.assertIn('title="Nov 10, 2026"', html)
        self.assertIn(f'href="{reverse("jobs:detail", args=[job.pk])}?back=', html)
        self.assertIn("save-button", html)

    def test_new_york_photo_is_self_hosted_and_credited(self):
        html = self.client.get(reverse("jobs:list")).content.decode()
        self.assertIn("/static/img/jobs-new-york.webp", html)
        self.assertIn("/static/img/jobs-new-york-1200.webp", html)
        self.assertNotIn("images.unsplash.com", html)
        self.assertIn("Mike Chavarri", html)

    def test_header_counts_roles_newest_first(self):
        make_job("A")
        make_job("B")
        self.assertContains(self.client.get(reverse("jobs:list")), "2 open roles · Newest first")

    def test_saved_job_row_shows_the_blue_saved_button(self):
        from tracker.models import SavedJob

        user = User.objects.create_user(email="saver@example.com", password=PASSWORD)
        job = make_job("Saved role")
        SavedJob.objects.create(user=user, job=job)
        self.client.force_login(user)
        html = self.client.get(reverse("jobs:list")).content.decode()
        self.assertIn('class="save-icon is-saved saved-label"', html)


class JobSearchTests(TestCase):
    """Issue #76: keyword search, several chips per group, all in the address and applied by the server."""

    def setUp(self):
        Company.objects.create(name="Ramp", stage=Company.Stage.SERIES_B_PLUS)
        Company.objects.create(name="Seedling AI", stage=Company.Stage.SEED)
        Company.objects.create(name="Tidewater Ventures", stage=Company.Stage.PRE_SEED)
        make_job("Chief of Staff", company="Ramp", location="New York, NY", role_type=Job.RoleType.STRATEGY)
        make_job("Product Manager", company="Seedling AI", location="Boston, MA", role_type=Job.RoleType.PRODUCT)
        make_job("Investment Associate", company="Tidewater Ventures", location="New Haven, CT",
                 role_type=Job.RoleType.VC_INVESTING)

    def titles(self, query):
        response = self.client.get("/jobs/" + query)
        self.assertEqual(response.status_code, 200)
        return sorted(job.title for job in response.context["jobs"])

    def test_search_matches_title_company_or_city_in_any_case(self):
        self.assertEqual(self.titles("?q=chief"), ["Chief of Staff"])
        self.assertEqual(self.titles("?q=RAMP"), ["Chief of Staff"])
        self.assertEqual(self.titles("?q=new"), ["Chief of Staff", "Investment Associate"])
        self.assertEqual(self.titles("?q=boston"), ["Product Manager"])

    def test_every_word_must_match_somewhere(self):
        self.assertEqual(self.titles("?q=product+boston"), ["Product Manager"])
        self.assertEqual(self.titles("?q=product+haven"), [])

    def test_search_box_keeps_the_words_and_shows_a_clear_link(self):
        response = self.client.get("/jobs/?q=++ramp++")
        self.assertContains(response, 'name="q" value="ramp"')
        self.assertContains(response, 'id="clear-filters"')
        self.assertContains(response, "1 open role matches your filters")

    def test_no_match_message_names_the_search(self):
        response = self.client.get("/jobs/?q=astronaut")
        self.assertContains(response, "No jobs match &ldquo;astronaut&rdquo;.")

    def test_several_roles_and_several_stages(self):
        self.assertEqual(self.titles("?role=strategy&role=product"), ["Chief of Staff", "Product Manager"])
        self.assertEqual(self.titles("?stage=seed&stage=pre_seed"), ["Investment Associate", "Product Manager"])
        self.assertEqual(self.titles("?role=strategy&role=product&stage=seed"), ["Product Manager"])

    def test_search_and_filters_combine(self):
        self.assertEqual(self.titles("?q=new&role=vc_investing"), ["Investment Associate"])
        self.assertEqual(self.titles("?q=new&location=New+York%2C+NY"), ["Chief of Staff"])

    def test_unknown_values_are_dropped_but_known_ones_still_apply(self):
        self.assertEqual(self.titles("?role=astronaut&role=strategy&stage=ipo"), ["Chief of Staff"])

    def test_search_text_is_escaped(self):
        response = self.client.get("/jobs/?q=%3Cscript%3Ealert(1)%3C%2Fscript%3E")
        self.assertNotContains(response, "<script>alert(1)</script>")
        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")

    def test_query_count_does_not_grow_with_search_words(self):
        # Locations + industries with open jobs + the jobs themselves (logged out: no session or saved jobs).
        with self.assertNumQueries(3):
            self.client.get("/jobs/?q=a+b+c+d&role=product&role=strategy&stage=seed")

    def test_home_search_box_and_role_chips_lead_here(self):
        home = self.client.get(reverse("home")).content.decode()
        self.assertRegex(home, r'<form[^>]*action="/jobs/"')
        self.assertIn('name="q"', home)
        self.assertIn('href="/jobs/?role=product"', home)
        self.assertEqual(self.titles("?role=product"), ["Product Manager"])


class JobPageDesignTests(TestCase):
    """Issue #77: house-colour banner, title and tags, sticky action card, phone action bar."""

    def setUp(self):
        self.job = make_job("Chief of Staff", company="Ramp", location="New York, NY", role_type=Job.RoleType.STRATEGY,
                            apply_url="https://ramp.example.com/careers/cos")
        Company.objects.filter(name="Ramp").update(
            brand_tint="#F1F7C9", website="https://www.ramp.com", description="Finance automation",
            stage=Company.Stage.SERIES_B_PLUS, location="New York, NY")
        self.url = reverse("jobs:detail", args=[self.job.pk])

    def test_header_with_house_colour_back_link_logo_and_company_line(self):
        # Clean header (mood board redesign): logo on the house colour, back link, company one-liner, website link.
        html = self.client.get(self.url).content.decode()
        self.assertIn('class="profile-head-logo tinted" style="--tint: #F1F7C9"', html)
        self.assertIn(f'href="{reverse("jobs:list")}">&larr; All jobs</a>', html)
        self.assertIn('href="https://www.ramp.com" target="_blank" rel="noopener noreferrer">ramp.com', html)
        self.assertIn("logo-64", html)
        self.assertIn('<span class="company-oneliner"> · Finance automation</span>', html)

    def test_header_leaves_out_what_the_company_does_not_have(self):
        Company.objects.filter(name="Ramp").update(description="", stage="", location="", website="")
        html = self.client.get(self.url).content.decode()
        self.assertNotIn('class="company-oneliner"', html)
        self.assertNotIn("ramp.com", html)

    def test_title_key_facts_posted_and_about_the_job(self):
        html = self.client.get(self.url).content.decode()
        self.assertIn("<h1>Chief of Staff</h1>", html)
        self.assertIn("<dt>Location</dt><dd>New York, NY</dd>", html)
        for tag in ["Strategy", "Series B+"]:
            self.assertIn(f'<span class="tag">{tag}</span>', html)
        self.assertIn("Posted <time", html)
        self.assertIn("<h2>About the job</h2>", html)

    def test_action_card_has_apply_save_and_tracker_link(self):
        user = User.objects.create_user(email="card@example.com", password=PASSWORD)
        self.client.force_login(user)
        html = self.client.get(self.url).content.decode()
        self.assertIn('<div class="job-actions head-actions"', html)
        self.assertIn("Apply now", html)
        self.assertIn(f'action="{reverse("tracker:save", args=[self.job.pk])}"', html)
        self.assertIn("Save job", html)
        self.assertIn('<div class="job-bar">', html)

    def test_saved_job_says_saved_and_opens_the_tracker(self):
        from tracker.models import SavedJob

        user = User.objects.create_user(email="saved@example.com", password=PASSWORD)
        SavedJob.objects.create(user=user, job=self.job)
        self.client.force_login(user)
        html = self.client.get(self.url).content.decode()
        self.assertIn("Saved · view saved jobs", html)
        self.assertNotIn(f'action="{reverse("tracker:save", args=[self.job.pk])}"', html)

    def test_logged_out_save_goes_to_sign_up_and_back(self):
        html = self.client.get(self.url).content.decode()
        self.assertIn(f'href="/signup/?next=/jobs/{self.job.pk}/"', html)

    def test_closed_job_has_notice_and_no_apply_but_can_still_be_saved_on_phones(self):
        Job.objects.filter(pk=self.job.pk).update(is_open=False)
        html = self.client.get(self.url).content.decode()
        self.assertIn('id="closed-notice"', html)
        self.assertNotIn("Apply on company site", html)
        self.assertNotIn("https://ramp.example.com/careers/cos", html)
        bar = html.split('<div class="job-bar">', 1)[1].split("</div>", 1)[0]
        self.assertIn("save-button", bar)  # review of #88: closed jobs could not be saved on a phone

    def test_apply_buttons_say_they_open_a_new_tab(self):
        html = self.client.get(self.url).content.decode()
        self.assertEqual(html.count("<span class=\"visually-hidden\"> (on the company's site, opens in a new tab)</span></a>"), 2)


class CompanyPagesDesignTests(TestCase):
    """Issue #78: company cards and company page in the new look."""

    def setUp(self):
        self.ramp = Company.objects.create(name="Ramp", brand_tint="#F1F7C9", website="https://ramp.com",
                                           description="Finance automation", stage=Company.Stage.SERIES_B_PLUS)
        self.job = make_job("Chief of Staff", company="Ramp")

    def test_company_cards_use_house_colour_and_logo_and_count_open_jobs(self):
        html = self.client.get(reverse("jobs:company_list")).content.decode()
        self.assertIn('class="company company-card directory-row"', html)
        self.assertIn('class="company-card-logo tinted directory-logo" style="--tint: #F1F7C9"', html)
        self.assertIn("logo-52", html)
        self.assertIn('<span class="open-count">1 open job</span>', html)

    def test_company_page_has_banner_and_job_rows_with_save(self):
        html = self.client.get(reverse("jobs:company_detail", args=[self.ramp.pk])).content.decode()
        self.assertIn('class="profile-head-logo tinted" style="--tint: #F1F7C9"', html)
        self.assertIn("&larr; All companies", html)
        self.assertIn('class="job job-row job-row-compact"', html)
        self.assertIn(f'href="/signup/?next=/companies/{self.ramp.pk}/"', html)  # logged-out Save

    def test_company_page_empty_state_points_to_other_jobs(self):
        Job.objects.update(is_open=False)
        response = self.client.get(reverse("jobs:company_detail", args=[self.ramp.pk]))
        self.assertContains(response, "No open jobs at Ramp right now.")
        self.assertContains(response, "See jobs at other startups")

    def test_phone_rule_for_company_rows_comes_after_tablet_rule(self):
        """Issue #101: in CSS the later rule wins, so the 56px phone rule must follow the 64px tablet rule."""
        from django.conf import settings
        css = (settings.BASE_DIR / "static" / "css" / "prospect.css").read_text()
        tablet = css.index(".job-row-compact { grid-template-columns: 64px")
        phone = css.index(".job-row-compact { grid-template-columns: 56px")
        self.assertLess(tablet, phone)


class LocationPlaceFilterTests(TestCase):
    """Issue #117: the Location filter groups every spelling of a city into one place."""

    def setUp(self):
        for title, location in [
            ("NY plain", "New York"),
            ("NY state", "New York, NY"),
            ("NY city", "New York City, NY"),
            ("NY HQ remote", "New York, NY (HQ) (Remote)"),
            ("Multi city", "San Francisco, CA, New York, NY, Portland, OR, or Remote within United States"),
            ("SF only", "San Francisco, CA"),
            ("Remote US", "Remote (US)"),
            ("Hyderabad job", "Hyderabad"),
            ("Europe remote", "Europe (Remote)"),
        ]:
            make_job(title, company=f"Co {title}", location=location)

    def titles(self, query):
        return sorted(job.title for job, *_ in self.client.get("/jobs/" + query).context["rows"])

    def test_new_york_finds_every_spelling(self):
        self.assertEqual(self.titles("?location=new-york"),
                         ["Multi city", "NY HQ remote", "NY city", "NY plain", "NY state"])

    def test_a_job_in_several_cities_shows_under_each(self):
        self.assertIn("Multi city", self.titles("?location=san-francisco"))
        self.assertIn("Multi city", self.titles("?location=portland"))

    def test_remote_includes_anything_marked_remote(self):
        self.assertEqual(self.titles("?location=remote"), ["Europe remote", "Multi city", "NY HQ remote", "Remote US"])

    def test_unknown_cities_still_get_a_place(self):
        self.assertEqual(self.titles("?location=hyderabad"), ["Hyderabad job"])
        self.assertEqual(self.titles("?location=europe"), ["Europe remote"])

    def test_dropdown_is_short_with_counts_and_remote_last(self):
        options = self.client.get("/jobs/").context["locations"]
        labels = [label for _, label, _ in options]
        self.assertEqual(labels[0], "New York")
        self.assertEqual(labels[-1], "Remote")
        self.assertEqual(dict((label, n) for _, label, n in options)["New York"], 5)
        self.assertEqual(len(labels), len(set(labels)))

    def test_old_raw_text_links_and_junk_still_work(self):
        self.assertEqual(len(self.titles("?location=New+York+City%2C+NY")), 5)  # old link -> New York
        self.assertEqual(len(self.titles("?location=Mars")), 9)  # unknown -> no filter, no error

    def test_combines_with_search(self):
        self.assertEqual(self.titles("?location=new-york&q=city"), ["Multi city", "NY city"])


class PlacesInTests(SimpleTestCase):
    def test_examples_from_real_job_boards(self):
        from .locations import places_in
        self.assertEqual(set(places_in("New York City, NY; San Francisco, CA")), {"new-york", "san-francisco"})
        self.assertEqual(set(places_in("London OR Berlin (Remote)")), {"london", "berlin", "remote"})
        self.assertEqual(set(places_in("Washington, D.C. (Remote)")), {"washington-dc", "remote"})
        self.assertEqual(set(places_in("Remote - US")), {"remote"})
        self.assertEqual(places_in("Stockholm, SWE (Remote)")["stockholm"], "Stockholm")
        self.assertEqual(places_in("United States"), {"united-states": "United States"})

    def test_odd_text_never_makes_a_blank_place(self):
        # Review of PR #127: punctuation-only or non-Latin text must not create an option with an empty value.
        from .locations import place_options, places_in
        self.assertEqual(places_in("—"), {})
        self.assertEqual(places_in("-"), {})
        self.assertNotIn("", [key for key, _, _ in place_options({"—": 2, "東京": 1, "New York": 3})])
        self.assertEqual(set(places_in("São Paulo")), {"sao-paulo"})

    def test_an_unlisted_second_city_gets_its_own_place(self):
        from .locations import places_in
        self.assertEqual(set(places_in("London or Paris")), {"london", "paris"})
        self.assertEqual(set(places_in("Remote (US); Paris, France")), {"remote", "paris"})
        self.assertEqual(set(places_in("Tampa Bay Area")), {"tampa-bay-area"})  # not San Francisco
        self.assertEqual(set(places_in("San Francisco, CA, New York, NY, Portland, OR, or Remote within Canada or United States")),
                         {"san-francisco", "new-york", "portland", "remote"})  # no "United States" place

    def test_words_that_are_never_places_are_skipped(self):
        # Issue #132: work-arrangement words must never appear in the Location filter.
        from .locations import places_in
        self.assertEqual(set(places_in("Remote/Hybrid")), {"remote"})
        self.assertEqual(places_in("On-site / Hybrid"), {})
        self.assertEqual(set(places_in("Full-time / Remote")), {"remote"})
        self.assertEqual(set(places_in("In-office (NYC) | Hybrid")), {"new-york"})
        self.assertEqual(places_in("Anywhere"), {})
        self.assertEqual(places_in("TBD"), {})

    def test_not_applicable_is_one_token(self):
        # Issue #132: "N/A" must not become the places "N" and "A".
        from .locations import places_in
        self.assertEqual(places_in("N/A"), {})
        self.assertEqual(set(places_in("Remote / N/A")), {"remote"})

    def test_state_abbreviation_before_or_is_not_the_word_or(self):
        # Issue #132: "Bend, OR or Boise, ID" is two cities, not a place called "or Boise".
        from .locations import places_in
        self.assertEqual(set(places_in("Bend, OR or Boise, ID")), {"bend", "boise"})
        self.assertEqual(set(places_in("Portland, OR or Seattle, WA")), {"portland", "seattle"})

    def test_remote_us_or_canada(self):
        # Issue #132: "Remote - US or Canada" should return only "remote", not split on US or.
        from .locations import places_in
        self.assertEqual(set(places_in("Remote - US or Canada")), {"remote"})

    def test_boston_denver(self):
        # Issue #132: Boston and Denver are separate cities split by "/".
        from .locations import places_in
        self.assertEqual(set(places_in("Boston/Denver")), {"boston", "denver"})

    def test_hybrid_on_site(self):
        # Issue #132: Hybrid/On-site should not produce place entries.
        from .locations import places_in
        self.assertEqual(places_in("Hybrid/On-site"), {})

    def test_part_time_onsite(self):
        # Issue #132: Part-time / Onsite should not produce place entries.
        from .locations import places_in
        self.assertEqual(places_in("Part-time / Onsite"), {})

    def test_n_a_or_remote(self):
        # Issue #132: "N/A or Remote" should return only "remote".
        from .locations import places_in
        self.assertEqual(set(places_in("N/A or Remote")), {"remote"})
