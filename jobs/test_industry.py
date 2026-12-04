"""Industry: each company has one; /jobs/ and /companies/ can be filtered by it."""

import os
import tempfile
from datetime import date
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from .management.commands.import_companies import parse_industry
from .models import Company, Job


class IndustryTestCase(TestCase):
    def setUp(self):
        self.ramp = Company.objects.create(name="Ramp", industry=Company.Industry.FINTECH, website="https://ramp.com")
        self.watershed = Company.objects.create(name="Watershed", industry=Company.Industry.CLIMATE)
        self.blank = Company.objects.create(name="Mystery Co")
        for company, title in [(self.ramp, "Strategy Associate"), (self.watershed, "Product Manager"),
                               (self.blank, "Operations Lead")]:
            Job.objects.create(company=company, title=title, location="New York, NY",
                               posted_date=date(2026, 11, 20), apply_url=f"https://example.com/{company.pk}")

    def titles(self, query=""):
        return [job.title for job in self.client.get(reverse("jobs:list") + query).context["jobs"]]


class JobListIndustryFilterTests(IndustryTestCase):
    def test_industry_chips_show_only_industries_with_open_jobs(self):
        response = self.client.get(reverse("jobs:list"))
        self.assertEqual([label for _, label in response.context["industry_choices"]], ["Fintech", "Climate"])
        self.assertContains(response, 'name="industry" value="fintech"')
        self.assertNotContains(response, 'value="health"')

    def test_filter_by_one_industry(self):
        self.assertEqual(self.titles("?industry=climate"), ["Product Manager"])

    def test_several_industries_match_any(self):
        self.assertEqual(sorted(self.titles("?industry=climate&industry=fintech")), ["Product Manager", "Strategy Associate"])

    def test_industry_combines_with_role(self):
        Job.objects.create(company=self.ramp, title="Product Lead", location="Remote", role_type=Job.RoleType.PRODUCT,
                           posted_date=date(2026, 11, 21), apply_url="https://example.com/pl")
        self.assertEqual(self.titles("?industry=fintech&role=product"), ["Product Lead"])

    def test_unknown_industry_is_ignored(self):
        self.assertEqual(len(self.titles("?industry=space-mining")), 3)

    def test_selected_industry_stays_ticked_and_clear_link_shows(self):
        response = self.client.get(reverse("jobs:list") + "?industry=fintech")
        self.assertContains(response, 'value="fintech" checked')
        self.assertContains(response, 'id="clear-filters"')

    def test_industry_tag_on_job_rows(self):
        self.assertContains(self.client.get(reverse("jobs:list")), '<span class="tag tag-industry">Fintech</span>', html=True)


class CompanyListIndustryTests(IndustryTestCase):
    def test_filter_companies_by_industry(self):
        response = self.client.get(reverse("jobs:company_list") + "?industry=climate")
        self.assertEqual([c.name for c in response.context["companies"]], ["Watershed"])

    def test_industry_chips_and_tag(self):
        response = self.client.get(reverse("jobs:company_list"))
        self.assertContains(response, 'name="industry" value="climate"')
        self.assertContains(response, ">Fintech</span>")


class ImportIndustryTests(TestCase):
    def test_parse_industry(self):
        for text, code in [("Fintech", "fintech"), ("ai & data", "ai_data"), ("AI_DATA", "ai_data"),
                           ("VC & investing", "investing"), ("", ""), ("space", "")]:
            with self.subTest(text=text):
                self.assertEqual(parse_industry(text), code)

    def test_csv_industry_column(self):
        f = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8", newline="")
        f.write("name,website,industry\nAcme,acme.com,Climate\nBeta,beta.com,Space\n")
        f.close()
        self.addCleanup(os.remove, f.name)
        out = StringIO()
        call_command("import_companies", f.name, stdout=out)
        self.assertEqual(Company.objects.get(name="Acme").industry, "climate")
        self.assertEqual(Company.objects.get(name="Beta").industry, "")
        self.assertIn("industry 'Space' not recognised", out.getvalue())

    def test_real_startups_file_has_an_industry_for_every_company(self):
        call_command("import_companies", "jobs/data/startups.csv", stdout=StringIO())
        self.assertFalse(Company.objects.filter(industry="").exists())
