"""Better role sorting (issue #95): which role a job title lands in, the three new roles (Finance, Growth / Marketing,
Sales / BD) everywhere roles are listed, and re-sorting the jobs already in the database.
No test calls a real job board or the real AI."""

import importlib
from datetime import date
from io import StringIO
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from profiles.models import ROLE_TYPE_CHOICES, Profile
from profiles.understand import SCHEMA, parse_preferences

from .job_boards import ROLE_RULES, Posting, classify_role
from .matching import match
from .models import Company, Job

Role = Job.RoleType
NEW_ROLES = [Role.FINANCE, Role.GROWTH_MARKETING, Role.SALES_BD]


class ClassifyRoleIssue95Tests(SimpleTestCase):
    def check(self, cases):
        for title, expected in cases.items():
            with self.subTest(title=title):
                self.assertEqual(classify_role(title), expected)

    def test_examples_from_the_issue(self):
        self.check({
            "Growth Lead, New Product": Role.GROWTH_MARKETING,
            "Associate, GTM Finance": Role.FINANCE,
            "Accounting manager": Role.FINANCE,
        })

    def test_new_roles(self):
        self.check({
            "Head of Tax": Role.FINANCE,
            "Strategic Finance Manager": Role.FINANCE,       # finance, even though it says "Strategic"
            "FP&A Manager": Role.FINANCE,
            "Senior Credit Analyst": Role.FINANCE,
            "Product Marketing Manager": Role.GROWTH_MARKETING,  # marketing, not Product
            "Content marketer": Role.GROWTH_MARKETING,
            "Head of Brand": Role.GROWTH_MARKETING,
            "Founding sales development representative": Role.SALES_BD,
            "Account Executive | Strategic": Role.SALES_BD,  # "Strategic" = big customers, not a strategy job
            "Business Development Representative - Canada": Role.SALES_BD,
            "Senior Strategic Partnerships Manager - VC & Accelerator Ecosystem": Role.SALES_BD,
            "Senior Product Partnerships Manager": Role.SALES_BD,  # partnerships, not Product
        })

    def test_tricky_titles(self):
        self.check({
            "Chief of Staff": Role.STRATEGY,
            "Chief of Staff, Sales": Role.STRATEGY,
            "Senior Manager, Customer Experience Strategy & Operations": Role.STRATEGY,
            "Sales Operations Lead": Role.OPERATIONS,        # an operations job on the sales team
            "Head of Procurement": Role.OPERATIONS,
            "Senior Recruiter - Sales": Role.OTHER,          # a recruiting job, not a sales job
            "Talent Partner, GTM": Role.OTHER,
            "Customer Success Manager, Strategic": Role.OTHER,
            "Channel Partner Manager, Accounting": Role.SALES_BD,  # "Accounting" is the customer segment
            "Senior Account Executive - Credit & Lending Products": Role.SALES_BD,
            "Technical Consultant, Workday Financial Planning | Enterprise": Role.OTHER,
            "Manager, Growth Sales": Role.SALES_BD,
            "Senior Counsel, Regulatory & Product": Role.OTHER,
            "Product Manager, Growth": Role.PRODUCT,
            "Investment Associate": Role.VC_INVESTING,
        })

    def test_vc_and_finance_titles_from_the_review(self):
        self.check({
            "Growth Equity Associate": Role.VC_INVESTING,    # not Growth / Marketing
            "Associate, Growth Investments": Role.VC_INVESTING,
            "VC Associate": Role.VC_INVESTING,
            "Investments Associate": Role.VC_INVESTING,
            "Associate, Ventures": Role.VC_INVESTING,
            "Investor Relations Manager": Role.FINANCE,      # a finance job, not investing
            "Head of Investor Relations": Role.FINANCE,
            "Chief Financial Officer": Role.FINANCE,
        })

    def test_no_growth_or_sales_false_positives(self):
        self.check({
            "Content Moderator": Role.OTHER,
            "Community Health Worker": Role.OTHER,
            "Operations Manager - San Juan, PR": Role.OPERATIONS,  # Puerto Rico, not public relations
            "Operations Manager - San Juan PR": Role.OPERATIONS,
            "Clinical Enablement Lead": Role.OTHER,          # not a sales enablement job
            # The narrow phrases still work:
            "Content Strategist": Role.GROWTH_MARKETING,
            "Community Manager": Role.GROWTH_MARKETING,
            "PR Manager": Role.GROWTH_MARKETING,
            "PR & Communications Lead": Role.GROWTH_MARKETING,
            "Sales Enablement Manager": Role.SALES_BD,
            "GTM enablement manager": Role.SALES_BD,
        })

    def test_design_and_technical_titles_are_still_skipped(self):
        for title in ["Product Designer", "Brand Designer", "Marketing Engineer",
                      "Member of Technical Staff - Product (Growth)", "Sales Engineer"]:
            with self.subTest(title=title):
                self.assertIsNone(classify_role(title))

    def test_whole_words_only(self):
        self.check({
            "Taxonomy Lead": Role.OTHER,                     # not "tax"
            "Salesforce Administrator Lead": Role.OTHER,     # not "sales"
            "Accountability Lead": Role.OTHER,               # not "accounting"
            "Product Lead": Role.PRODUCT,                    # "pr" is not public relations here
        })

    def test_every_role_has_a_rule(self):
        self.assertEqual({rule[0] for rule in ROLE_RULES}, set(Role))


def make_company(name="Acme Fake"):
    return Company.objects.create(name=name, careers_url="https://job-boards.greenhouse.io/acmefake")


def make_job(company, title, role, source=Job.Source.GREENHOUSE, url=None, **extra):
    return Job.objects.create(
        company=company, title=title, role_type=role, source=source, location="New York, NY",
        posted_date=date(2026, 11, 20), apply_url=url or f"https://x.example.com/{title.replace(' ', '-')}", **extra)


class ReclassifyRolesTests(TestCase):
    def setUp(self):
        self.acme = make_company()
        self.seen = timezone.now()
        self.accounting = make_job(self.acme, "Accounting manager", Role.OTHER, description="<p>Books</p>",
                                   last_seen_at=self.seen)
        self.ae = make_job(self.acme, "Account Executive | Strategic", Role.OTHER, is_open=False)
        self.pm = make_job(self.acme, "Product Manager", Role.PRODUCT)
        self.by_hand = make_job(self.acme, "Accounting Lead", Role.STRATEGY, source=Job.Source.MANUAL)
        self.engineer = make_job(self.acme, "Senior Software Engineer", Role.OTHER)  # imported with --all-roles

    def run_command(self, *args):
        out = StringIO()
        call_command("reclassify_roles", *args, stdout=out)
        return out.getvalue()

    def test_resorts_imported_jobs_and_only_changes_the_role(self):
        before = {job.pk: job for job in Job.objects.all()}
        output = self.run_command()
        self.assertIn("moved 2 job(s)", output)
        after = {job.pk: job for job in Job.objects.all()}
        self.assertEqual(after[self.accounting.pk].role_type, Role.FINANCE)
        self.assertEqual(after[self.ae.pk].role_type, Role.SALES_BD)   # closed jobs too, in case they reopen
        self.assertEqual(after[self.pm.pk].role_type, Role.PRODUCT)
        self.assertEqual(after[self.by_hand.pk].role_type, Role.STRATEGY)  # picked by a person: left alone
        self.assertEqual(after[self.engineer.pk].role_type, Role.OTHER)    # fits no rule: left alone
        for pk, old in before.items():
            for field in ["title", "location", "posted_date", "apply_url", "source", "is_open", "last_seen_at",
                          "description", "department", "company_id"]:
                self.assertEqual(getattr(after[pk], field), getattr(old, field), f"{old.title}: {field}")

    def test_running_twice_changes_nothing_the_second_time(self):
        self.run_command()
        roles = dict(Job.objects.values_list("pk", "role_type"))
        output = self.run_command()
        self.assertIn("moved 0 job(s)", output)
        self.assertEqual(dict(Job.objects.values_list("pk", "role_type")), roles)

    def test_dry_run_saves_nothing(self):
        output = self.run_command("--dry-run")
        self.assertIn("would move 2 job(s)", output)
        self.assertEqual(Job.objects.get(pk=self.accounting.pk).role_type, Role.OTHER)

    def test_the_migration_resorts_existing_jobs_and_is_idempotent(self):
        migration = importlib.import_module("jobs.migrations.0009_more_roles")
        migration.resort_imported_jobs(apps, None)
        self.assertEqual(Job.objects.get(pk=self.accounting.pk).role_type, Role.FINANCE)
        migration.resort_imported_jobs(apps, None)
        self.assertEqual(Job.objects.get(pk=self.accounting.pk).role_type, Role.FINANCE)

    def test_reimporting_resorts_existing_jobs(self):
        url = self.accounting.apply_url
        posting = Posting(title="Accounting manager", location="New York, NY", apply_url=url,
                          posted_date=date(2026, 11, 20))
        with patch("jobs.management.commands.import_jobs.fetch_jobs", return_value=[posting]):
            call_command("import_jobs", stdout=StringIO())
        self.assertEqual(Job.objects.get(apply_url=url).role_type, Role.FINANCE)


class NewRolesEverywhereTests(TestCase):
    def setUp(self):
        self.acme = make_company()
        self.finance_job = make_job(self.acme, "Accounting manager", Role.FINANCE)
        self.sales_job = make_job(self.acme, "Account Executive", Role.SALES_BD)

    def test_jobs_filter_has_the_new_roles_and_filters_by_them(self):
        page = self.client.get(reverse("jobs:list"))
        for role in NEW_ROLES:
            self.assertContains(page, f'name="role" value="{role.value}"')
        page = self.client.get(reverse("jobs:list"), {"role": "finance"})
        self.assertContains(page, "Accounting manager")
        self.assertNotContains(page, ">Account Executive<")

    def test_home_page_role_chips_include_the_new_roles(self):
        page = self.client.get(reverse("home"))
        for role in NEW_ROLES:
            self.assertContains(page, f"?role={role.value}")

    def test_profile_chips_and_ai_schema_list_the_new_roles(self):
        self.assertEqual(ROLE_TYPE_CHOICES, list(Role.choices))
        enum = SCHEMA["schema"]["properties"]["role_types"]["items"]["enum"]
        for role in NEW_ROLES:
            self.assertIn(role.value, enum)
        reply = '{"role_types": ["finance", "sales_bd"], "industries": [], "stages": [], "locations": [], ' \
                '"keywords": [], "background": ""}'
        self.assertEqual(parse_preferences(reply)["role_types"], ["finance", "sales_bd"])

        user = get_user_model().objects.create_user(email="t@example.com", password="s3cure-pass-123")
        Profile.objects.create(user=user, about="Finance or sales at a seed fintech", preferred_role_types=["finance"])
        self.client.force_login(user)
        page = self.client.get(reverse("profiles:edit"))
        for role in NEW_ROLES:
            self.assertContains(page, f'name="value" value="{role.value}"')

    def test_matching_counts_a_new_role(self):
        profile = Profile(preferred_role_types=["finance"])
        score, reasons = match(self.finance_job, profile)
        self.assertIn("Finance", reasons)
        self.assertGreater(score, 0)
        self.assertNotIn("Finance", match(self.sales_job, profile)[1])
