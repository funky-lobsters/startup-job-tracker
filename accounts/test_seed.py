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


class FakeClock:
    """Stands in for time.monotonic: time only moves when a fake slow website says so."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@override_settings(SEED_IMPORTS_REAL_JOBS=True, SEED_IMPORT_SECONDS=30)
@patch.dict(os.environ, ENV)
class SeedTimeLimitTests(TestCase):
    """Issue #69: the network part of seed (job import + logo colours) has one total time limit, so a slow website
    can never keep the site from waking up. No real network: the job boards and logos are fakes, and so is the clock."""

    FETCH_JOBS = "jobs.management.commands.import_jobs.fetch_jobs"
    FETCH_IMAGE = "jobs.tints.fetch_image"

    def setUp(self):
        self.clock = FakeClock()
        patcher = patch("time.monotonic", self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.boards = []  # job boards read, in order
        self.board_options = []

    def slow_board(self, seconds):
        from datetime import date

        from jobs.job_boards import Posting

        def fetch(provider, board, **options):
            self.boards.append(board)
            self.board_options.append(options)
            self.clock.now += seconds
            return [Posting(title="Product Manager", location="New York, NY",
                            apply_url=f"https://example.com/{board}/pm", posted_date=date(2026, 11, 30))]
        return fetch

    def test_slow_boards_stop_new_companies_and_the_skipped_ones_are_listed(self):
        with patch(self.FETCH_JOBS, side_effect=self.slow_board(12)), patch(self.FETCH_IMAGE) as fetch_image:
            out, _ = run_seed()
        # 12 s each against a 30 s budget: companies start at 0, 12 and 24 s; at 36 s no new one starts.
        self.assertEqual(len(self.boards), 3)
        self.assertIn("Time limit reached: 5 companies left for the next run (Mercury, Modal, Outreach, Ramp, Watershed)", out)
        # The time is used up, so no logo is downloaded either; they are listed for later.
        fetch_image.assert_not_called()
        self.assertIn("Time limit reached: 8 logos left for the next run (Faire, Hex, Linear, Mercury", out)
        self.assertIn("Seed complete", out)
        self.assertEqual(User.objects.count(), 2)  # the accounts never depend on the import

    def test_seed_uses_quick_requests_but_the_standalone_import_keeps_its_defaults(self):
        with patch(self.FETCH_JOBS, side_effect=self.slow_board(0)), \
                patch(self.FETCH_IMAGE, side_effect=TimeoutError("no network in tests")):
            run_seed()
            self.assertTrue(self.board_options)
            self.assertTrue(all(options.get("quick") is True for options in self.board_options))
            self.board_options.clear()
            call_command("import_jobs", stdout=StringIO())
        self.assertTrue(self.board_options)
        self.assertTrue(all("quick" not in options for options in self.board_options))  # 20 s timeout, as before

    def test_runs_twice_without_duplicates_and_the_next_start_continues_where_the_last_stopped(self):
        from jobs.models import Company, Job

        with patch(self.FETCH_JOBS, side_effect=self.slow_board(12)), \
                patch(self.FETCH_IMAGE, side_effect=TimeoutError("no network in tests")):
            run_seed()
            first = list(self.boards)
            self.boards.clear()
            run_seed()
            second = list(self.boards)
        self.assertEqual(len(first), 3)
        self.assertEqual(len(second), 3)
        self.assertFalse(set(first) & set(second))  # longest-waiting first: the companies skipped last time go now
        self.assertEqual(User.objects.count(), 2)
        self.assertEqual(Job.objects.filter(company__careers_url__gt="").count(), 6)  # one job per board read, no copies
        self.assertEqual(Company.objects.filter(name="Ramp").count(), 1)

    def test_slow_logos_also_stop_at_the_time_limit(self):
        def slow_logo(url):
            self.clock.now += 12
            raise TimeoutError("slow logo")

        with patch(self.FETCH_JOBS, side_effect=self.slow_board(0)), \
                patch(self.FETCH_IMAGE, side_effect=slow_logo) as fetch_image:
            out, _ = run_seed()
        self.assertEqual(fetch_image.call_count, 3)
        self.assertIn("Time limit reached: 5 logos left for the next run", out)

    def test_logos_that_failed_are_not_retried_on_every_start_but_the_daily_refresh_retries_them(self):
        from jobs.models import Company

        with patch(self.FETCH_JOBS, side_effect=self.slow_board(0)), \
                patch(self.FETCH_IMAGE, side_effect=TimeoutError("no network in tests")) as fetch_image:
            run_seed()
            tried_first = fetch_image.call_count
            run_seed()
            tried_again = fetch_image.call_count - tried_first
            call_command("pick_brand_tints", stdout=StringIO())  # what the daily refresh runs
            tried_by_daily_refresh = fetch_image.call_count - tried_first - tried_again
        self.assertEqual(tried_first, 8)  # the 8 real startups have a logo; the demo companies have none
        self.assertEqual(tried_again, 0)
        self.assertEqual(tried_by_daily_refresh, 8)
        self.assertFalse(Company.objects.filter(brand_tint="", brand_tint_tried_at__isnull=True)
                         .exclude(website="").exists())

    def test_seed_retries_a_failed_logo_after_a_week_oldest_first(self):
        from datetime import timedelta

        from django.utils import timezone

        from jobs.models import Company

        with patch(self.FETCH_JOBS, side_effect=self.slow_board(0)), \
                patch(self.FETCH_IMAGE, side_effect=TimeoutError("no network in tests")):
            run_seed()  # every logo fails once
        now = timezone.now()
        Company.objects.filter(name="Ramp").update(brand_tint_tried_at=now - timedelta(days=8))
        Company.objects.filter(name="Linear").update(brand_tint_tried_at=now - timedelta(days=30))
        Company.objects.filter(name="Hex").update(brand_tint_tried_at=now - timedelta(days=6))  # not a week yet
        with patch(self.FETCH_JOBS, side_effect=self.slow_board(0)), \
                patch(self.FETCH_IMAGE, side_effect=TimeoutError("still no logo")) as fetch_image:
            run_seed()
        urls = [call.args[0] for call in fetch_image.call_args_list]
        self.assertEqual(len(urls), 2)
        self.assertIn("linear.app", urls[0])  # waited longest, so it goes first
        self.assertIn("ramp.com", urls[1])
        ramp = Company.objects.get(name="Ramp")
        self.assertGreater(ramp.brand_tint_tried_at, now - timedelta(minutes=1))  # tried again: next retry in a week

    @override_settings(SEED_IMPORT_SECONDS=0)
    def test_zero_seconds_skips_all_network_work(self):
        with patch(self.FETCH_JOBS) as fetch_jobs, patch(self.FETCH_IMAGE) as fetch_image:
            out, _ = run_seed()
        fetch_jobs.assert_not_called()
        fetch_image.assert_not_called()
        self.assertIn("Seed complete", out)


class SeedTimeLimitSettingTests(TestCase):
    def test_time_limit_comes_from_an_environment_variable_with_a_safe_default(self):
        from config.settings import env_seconds

        for value, expected in [(None, 30), ("", 30), ("12.5", 12.5), ("0", 0), ("abc", 30), ("-5", 30)]:
            env = {} if value is None else {"SEED_IMPORT_SECONDS": value}
            with patch.dict(os.environ, env, clear=True):
                self.assertEqual(env_seconds("SEED_IMPORT_SECONDS", default=30), expected, value)
