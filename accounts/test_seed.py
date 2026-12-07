import os
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings

User = get_user_model()
ENV = {"GRADER_ADMIN_PASSWORD": "admin-test-pass-123", "GRADER_MEMBER_PASSWORD": "member-test-pass-456"}


def run_seed():
    out, err = StringIO(), StringIO()
    call_command("seed", stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


class SeedCommandTests(TestCase):
    @patch.dict(os.environ, ENV)
    def test_creates_grader_accounts_that_can_log_in(self):
        run_seed()
        admin = User.objects.get(email="admin@example.com")
        member = User.objects.get(email="member@example.com")
        self.assertTrue(admin.is_superuser and admin.is_staff)
        self.assertFalse(member.is_staff or member.is_superuser)
        self.assertTrue(self.client.login(username="admin@example.com", password=ENV["GRADER_ADMIN_PASSWORD"]))
        self.assertTrue(self.client.login(username="member@example.com", password=ENV["GRADER_MEMBER_PASSWORD"]))

    @patch.dict(os.environ, ENV)
    def test_is_idempotent(self):
        run_seed()
        run_seed()
        run_seed()
        self.assertEqual(User.objects.count(), 2)

    @patch.dict(os.environ, ENV)
    def test_resets_changed_password_and_permissions(self):
        run_seed()
        member = User.objects.get(email="member@example.com")
        member.set_password("something-else-789")
        member.is_active = False
        member.save()
        run_seed()
        self.assertTrue(self.client.login(username="member@example.com", password=ENV["GRADER_MEMBER_PASSWORD"]))

    @patch.dict(os.environ, {**ENV, "GRADER_ADMIN_EMAIL": "Grader@Example.com"})
    def test_custom_email(self):
        run_seed()
        self.assertTrue(User.objects.filter(email="grader@example.com", is_superuser=True).exists())

    @patch.dict(os.environ, {}, clear=True)
    def test_missing_passwords_skip_without_failing(self):
        out, err = run_seed()
        self.assertEqual(User.objects.count(), 0)
        self.assertIn("GRADER_ADMIN_PASSWORD is not set", err)
        self.assertIn("Seed complete", out)


class SeedRealJobsTests(TestCase):
    """Issue #67: seed also loads the real startups and imports their jobs, without ever breaking."""

    CALL = "accounts.management.commands.seed.call_command"

    def test_off_during_tests_by_default(self):
        with patch(self.CALL) as fake:
            run_seed()
        fake.assert_not_called()

    @override_settings(SEED_IMPORTS_REAL_JOBS=True)
    @patch.dict(os.environ, ENV)
    def test_loads_real_startups_then_imports_their_jobs(self):
        with patch(self.CALL) as fake:
            out, _ = run_seed()
        commands = [call.args[0] for call in fake.call_args_list]
        self.assertEqual(commands, ["import_companies", "import_jobs", "pick_brand_tints"])  # tints: issue #73
        self.assertTrue(str(fake.call_args_list[0].args[1]).endswith("jobs/data/startups.csv"))
        self.assertIn("Seed complete", out)

    @override_settings(SEED_IMPORTS_REAL_JOBS=True)
    @patch.dict(os.environ, ENV)
    def test_import_problem_is_only_a_warning_and_keeps_accounts(self):
        with patch(self.CALL, side_effect=RuntimeError("network down")):
            out, err = run_seed()
        self.assertIn("Real job import skipped (RuntimeError: network down)", err)
        self.assertIn("Seed complete", out)
        self.assertEqual(User.objects.count(), 2)  # grader accounts were still saved

    @override_settings(SEED_IMPORTS_REAL_JOBS=True)
    def test_skip_real_jobs_option(self):
        with patch(self.CALL) as fake:
            call_command("seed", "--skip-real-jobs", stdout=StringIO(), stderr=StringIO())
        fake.assert_not_called()

    @override_settings(SEED_IMPORTS_REAL_JOBS=True)
    @patch.dict(os.environ, ENV)
    def test_end_to_end_with_fake_job_boards(self):
        from datetime import date

        from jobs.job_boards import Posting
        from jobs.models import Company, Job

        def fake_fetch(provider, board, **options):
            return [Posting(title="Product Manager", location="New York, NY",
                            apply_url=f"https://example.com/{board}/pm", posted_date=date(2026, 11, 30))]

        with patch("jobs.management.commands.import_jobs.fetch_jobs", side_effect=fake_fetch), \
                patch("jobs.tints.fetch_image", side_effect=TimeoutError("no network in tests")):
            run_seed()
            run_seed()  # twice: still no duplicates
        real = Company.objects.exclude(careers_url="")
        self.assertGreaterEqual(real.count(), 5)
        self.assertEqual(Job.objects.filter(company__in=real).count(), real.count())  # one job each
        self.assertTrue(Company.objects.filter(name="Ramp", careers_url="https://jobs.ashbyhq.com/ramp").exists())
