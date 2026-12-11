"""Tests for "Recommended for you". The real AI is never called: OpenRouter is always mocked."""

import json
import urllib.error
from datetime import date
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from jobs.models import Company, Job
from profiles.models import Profile

from .ai import AIError, build_messages, call_openrouter, parse_recommendations

User = get_user_model()
PASSWORD = "s3cure-pass-123"
FAKE_KEY = "sk-or-v1-test-key-not-real"
CALL_AI = "recommendations.ai.call_openrouter"


def ai_reply(*pairs):
    """What the model would answer: JSON with job ids and reasons."""
    return json.dumps({"recommendations": [{"job_id": job_id, "reason": reason} for job_id, reason in pairs]})


class RecommendationsTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="seeker@example.com", password=PASSWORD)
        self.url = reverse("recommendations:list")
        self.update_url = reverse("recommendations:update")
        seed = Company.objects.create(name="Lumen Labs", stage=Company.Stage.SEED)
        fund = Company.objects.create(name="Harbor Ventures", stage=Company.Stage.SERIES_A)
        self.pm_job = Job.objects.create(
            company=seed, title="Product Manager", location="New York, NY", role_type=Job.RoleType.PRODUCT,
            posted_date=date(2026, 11, 10), apply_url="https://lanternfish-labs.example.com/careers/pm",
        )
        self.vc_job = Job.objects.create(
            company=fund, title="Investment Associate", location="Remote", role_type=Job.RoleType.VC_INVESTING,
            posted_date=date(2026, 11, 9), apply_url="https://harbor-ventures.example.com/jobs/associate",
        )

    def make_profile(self, user=None):
        return Profile.objects.create(
            user=user or self.user,
            about="Second-year MBA, two years in consulting. I want a product or VC role at a seed startup.",
            preferred_role_types=["product", "vc_investing"],
            preferred_locations="New York, Remote",
            preferred_stages=["seed"],
        )


class RecommendationsPageTests(RecommendationsTestCase):
    def test_url_is_recommendations(self):
        self.assertEqual(self.url, "/recommendations/")


    @patch(CALL_AI)
    def test_shows_recommended_jobs_with_reasons_and_links(self, fake_ai):
        self.make_profile()
        fake_ai.return_value = ai_reply(
            (self.vc_job.id, "You know financial modeling, which this fund needs."),
            (self.pm_job.id, "You did customer interviews in consulting."),
        )
        self.client.force_login(self.user)
        response = self.client.post(self.update_url)

        self.assertEqual(response.status_code, 200)
        fake_ai.assert_called_once()
        self.assertContains(response, "Investment Associate")
        self.assertContains(response, "You know financial modeling, which this fund needs.")
        self.assertContains(response, "Product Manager")
        self.assertContains(response, 'href="https://harbor-ventures.example.com/jobs/associate"')
        self.assertContains(response, 'target="_blank"')
        # Best fit first, in the order the AI gave.
        html = response.content.decode()
        self.assertLess(html.index("Investment Associate"), html.index("Product Manager"))

    @patch(CALL_AI)
    def test_each_job_links_to_its_detail_page_and_apply_opens_new_tab(self, fake_ai):
        self.make_profile()
        fake_ai.return_value = ai_reply((self.pm_job.id, "You did customer interviews in consulting."))
        self.client.force_login(self.user)
        response = self.client.post(self.update_url)

        self.assertContains(
            response, f'<a href="/jobs/{self.pm_job.id}/">Product Manager</a>', html=True,
        )
        self.assertContains(
            response,
            '<a class="button-primary button-small pick-apply" href="https://lanternfish-labs.example.com/careers/pm" '
            'target="_blank" rel="noopener noreferrer" role="button">'
            'Apply<span class="visually-hidden"> (opens in a new tab)</span></a>',
            html=True,
        )
        # Screen readers hear that Apply opens a new tab (same hint as the job page).
        self.assertContains(response, '<span class="visually-hidden"> (opens in a new tab)</span>', count=1)

    @patch(CALL_AI)
    def test_profile_and_jobs_are_sent_to_the_ai(self, fake_ai):
        self.make_profile()
        fake_ai.return_value = ai_reply()
        self.client.force_login(self.user)
        self.client.post(self.update_url)

        messages = fake_ai.call_args.args[0]
        prompt = messages[-1]["content"]
        self.assertIn("two years in consulting", prompt)
        self.assertIn("VC / Investing", prompt)
        self.assertIn(f"id {self.pm_job.id}: Product Manager at Lumen Labs", prompt)

    @patch(CALL_AI)
    def test_no_profile_asks_to_fill_it_in(self, fake_ai):
        self.client.force_login(self.user)
        response = self.client.get(self.url)

        self.assertContains(response, 'id="needs-profile"')
        self.assertContains(response, f'href="{reverse("profiles:edit")}"')
        fake_ai.assert_not_called()  # no point asking the AI (or paying for it)

    @patch(CALL_AI)
    def test_empty_profile_also_asks_to_fill_it_in(self, fake_ai):
        Profile.objects.create(user=self.user)
        self.client.force_login(self.user)
        response = self.client.get(self.url)

        self.assertContains(response, 'id="needs-profile"')
        fake_ai.assert_not_called()

    @patch(CALL_AI)
    def test_no_jobs_says_so_without_calling_the_ai(self, fake_ai):
        self.make_profile()
        Job.objects.all().delete()
        self.client.force_login(self.user)
        response = self.client.get(self.url)

        self.assertContains(response, 'id="no-jobs"')
        fake_ai.assert_not_called()

    @patch(CALL_AI, side_effect=AIError("OpenRouter call failed"))
    def test_ai_error_shows_friendly_message(self, fake_ai):
        self.make_profile()
        self.client.force_login(self.user)
        response = self.client.post(self.update_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="ai-error"')
        self.assertContains(response, "get recommendations right now")

    @patch(CALL_AI, return_value="this is not JSON")
    def test_nonsense_reply_shows_friendly_message(self, fake_ai):
        self.make_profile()
        self.client.force_login(self.user)
        response = self.client.post(self.update_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="ai-error"')

    @patch(CALL_AI)
    def test_no_good_match_says_so(self, fake_ai):
        self.make_profile()
        fake_ai.return_value = ai_reply()
        self.client.force_login(self.user)
        response = self.client.post(self.update_url)

        self.assertContains(response, 'id="no-matches"')

    @override_settings(OPENROUTER_API_KEY="")
    def test_missing_api_key_shows_friendly_message(self):
        self.make_profile()
        self.client.force_login(self.user)
        with patch("urllib.request.urlopen") as fake_urlopen:
            response = self.client.post(self.update_url)
            fake_urlopen.assert_not_called()
        self.assertContains(response, 'id="ai-error"')

    @patch(CALL_AI)
    def test_uses_my_own_profile_only(self, fake_ai):
        other = User.objects.create_user(email="other@example.com", password=PASSWORD)
        self.make_profile(user=other)  # someone else has a profile, I don't
        self.client.force_login(self.user)
        response = self.client.get(self.url)

        self.assertContains(response, 'id="needs-profile"')
        fake_ai.assert_not_called()

    def test_nav_has_for_you_link(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("jobs:list"))
        self.assertContains(response, f'href="{self.url}"')


class LoggedOutForYouTests(RecommendationsTestCase):
    """Issue #129: logged out, For you explains itself and shows example jobs instead of sending you to log in."""

    def add_newer_jobs(self):
        """Two more companies with newer jobs, plus a second newer job at one of them."""
        rocket = Company.objects.create(name="Rocket Robotics", stage=Company.Stage.SEED)
        tidal = Company.objects.create(name="Tidal Health", stage=Company.Stage.SERIES_A)
        jobs = {
            "rocket_new": Job.objects.create(company=rocket, title="Chief of Staff", location="Boston, MA",
                                             posted_date=date(2026, 11, 20), apply_url="https://rocket.example.com/cos"),
            "rocket_old": Job.objects.create(company=rocket, title="BizOps Associate", location="Boston, MA",
                                             posted_date=date(2026, 11, 19), apply_url="https://rocket.example.com/bizops"),
            "tidal": Job.objects.create(company=tidal, title="Strategy Lead", location="Remote",
                                        posted_date=date(2026, 11, 18), apply_url="https://tidal.example.com/strategy"),
        }
        return jobs

    @patch(CALL_AI)
    def test_real_page_with_explanation_banner_and_next_links(self, fake_ai):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "recommendations/logged_out.html")
        self.assertContains(response, "<h1>Recommended for you</h1>", html=True)
        self.assertContains(response, "our AI picks up to 5 open")
        self.assertContains(response, "Log in or sign up to get picks for you")
        self.assertContains(response, f'href="{reverse("signup")}?next=/recommendations/"')
        self.assertContains(response, f'href="{reverse("login")}?next=/recommendations/"')
        fake_ai.assert_not_called()

    @patch(CALL_AI)
    def test_shows_three_newest_jobs_from_different_companies_as_examples(self, fake_ai):
        jobs = self.add_newer_jobs()
        response = self.client.get(self.url)
        examples = response.context["examples"]
        self.assertEqual(examples, [jobs["rocket_new"], jobs["tidal"], self.pm_job])
        self.assertContains(response, 'class="recommendation pick-card example-pick"', count=3)
        self.assertContains(response, ">Example</span>", count=3)
        for job in examples:
            self.assertContains(response, job.title)
            self.assertContains(response, f'href="{reverse("jobs:detail", args=[job.pk])}"')
        self.assertNotContains(response, "BizOps Associate")  # a second job from a company already shown
        fake_ai.assert_not_called()

    def test_fills_up_from_the_same_company_when_few_companies(self):
        self.vc_job.delete()
        extra = Job.objects.create(company=self.pm_job.company, title="Founding Ops", location="NYC",
                                   posted_date=date(2026, 11, 1), apply_url="https://lanternfish-labs.example.com/ops")
        self.assertEqual(self.client.get(self.url).context["examples"], [self.pm_job, extra])

    def test_closed_jobs_are_never_examples(self):
        self.pm_job.is_open = False
        self.pm_job.save()
        response = self.client.get(self.url)
        self.assertEqual(response.context["examples"], [self.vc_job])
        self.assertNotContains(response, "Product Manager")

    def test_no_jobs_still_shows_the_explanation_and_banner(self):
        Job.objects.all().delete()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Log in or sign up to get picks for you")
        self.assertNotContains(response, "What picks look like")

    @patch(CALL_AI)
    def test_no_ai_call_even_with_a_profile_in_the_database(self, fake_ai):
        self.make_profile()
        self.client.get(self.url)
        self.client.get(self.url)
        fake_ai.assert_not_called()

    def test_one_query_however_many_jobs(self):
        self.add_newer_jobs()
        with self.assertNumQueries(1):  # the example jobs with their companies, nothing else
            self.client.get(self.url)

    def test_logged_in_page_is_unchanged(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertTemplateUsed(response, "recommendations/list.html")
        self.assertNotContains(response, "Log in or sign up to get picks for you")
        self.assertContains(response, 'id="needs-profile"')

    @patch(CALL_AI)
    def test_update_still_needs_login_and_never_calls_the_ai(self, fake_ai):
        response = self.client.post(self.update_url, {"force": "1"})
        self.assertRedirects(response, f"{reverse('login')}?next={self.update_url}", fetch_redirect_response=False)
        fake_ai.assert_not_called()


class SavedPicksTests(RecommendationsTestCase):
    """Like a feed: opening the page never waits for the AI. Picks are saved and shown at once;
    when the profile or the jobs change, fresh picks are fetched in the background (issue: For you is slow)."""

    FETCH = {"HTTP_X_REQUESTED_WITH": "fetch"}

    def setUp(self):
        super().setUp()
        self.profile = self.make_profile()
        self.client.force_login(self.user)

    def get_picks(self, fake_ai, *pairs, **extra):
        fake_ai.return_value = ai_reply(*pairs)
        return self.client.post(self.update_url, **extra)

    @patch(CALL_AI)
    def test_opening_the_page_never_calls_the_ai(self, fake_ai):
        response = self.client.get(self.url)

        fake_ai.assert_not_called()
        self.assertContains(response, 'id="updating"')  # first visit: spinner while picks load in the background
        self.assertContains(response, 'data-needs-update="true"')
        self.assertContains(response, f'data-update-url="{self.update_url}"')

    @patch(CALL_AI)
    def test_saved_picks_show_instantly_on_the_next_visit(self, fake_ai):
        self.get_picks(fake_ai, (self.vc_job.id, "You know financial modeling."))
        fake_ai.reset_mock()

        response = self.client.get(self.url)

        fake_ai.assert_not_called()
        self.assertContains(response, "Investment Associate")
        self.assertContains(response, "You know financial modeling.")
        self.assertContains(response, 'data-needs-update="false"')
        self.assertNotContains(response, 'id="updating"')
        self.assertContains(response, "Picked by our AI")

    @patch(CALL_AI)
    def test_asking_again_without_changes_does_not_call_the_ai(self, fake_ai):
        self.get_picks(fake_ai, (self.vc_job.id, "You know financial modeling."))
        fake_ai.reset_mock()

        response = self.client.post(self.update_url)

        fake_ai.assert_not_called()
        self.assertContains(response, "You know financial modeling.")

    @patch(CALL_AI)
    def test_profile_change_keeps_old_picks_visible_and_marks_them_for_update(self, fake_ai):
        self.get_picks(fake_ai, (self.vc_job.id, "You know financial modeling."))
        self.profile.keywords = ["SQL", "growth marketing"]
        self.profile.save()
        fake_ai.reset_mock()

        response = self.client.get(self.url)

        fake_ai.assert_not_called()
        self.assertContains(response, "You know financial modeling.")  # old picks stay on screen meanwhile
        self.assertContains(response, 'data-needs-update="true"')
        self.assertContains(response, 'id="updating"')

        self.get_picks(fake_ai, (self.pm_job.id, "Growth marketing fits this product role."))
        fake_ai.assert_called_once()
        response = self.client.get(self.url)
        self.assertContains(response, "Growth marketing fits this product role.")
        self.assertNotContains(response, "You know financial modeling.")
        self.assertContains(response, 'data-needs-update="false"')

    @patch(CALL_AI)
    def test_new_job_marks_picks_for_update(self, fake_ai):
        self.get_picks(fake_ai, (self.vc_job.id, "You know financial modeling."))
        Job.objects.create(
            company=self.vc_job.company, title="Platform Associate", location="Remote",
            role_type=Job.RoleType.VC_INVESTING, posted_date=date(2026, 11, 20),
            apply_url="https://harbor-ventures.example.com/jobs/platform",
        )
        response = self.client.get(self.url)
        self.assertContains(response, 'data-needs-update="true"')

    @patch(CALL_AI)
    def test_refresh_button_asks_the_ai_again(self, fake_ai):
        self.get_picks(fake_ai, (self.vc_job.id, "You know financial modeling."))
        fake_ai.reset_mock()

        page = self.client.get(self.url)
        self.assertContains(page, 'name="force" value="1"')
        self.get_picks(fake_ai, (self.pm_job.id, "A fresh take."), data={"force": "1"})

        fake_ai.assert_called_once()
        self.assertContains(self.client.get(self.url), "A fresh take.")

    @patch(CALL_AI)
    def test_background_request_gets_just_the_results_part(self, fake_ai):
        response = self.get_picks(fake_ai, (self.vc_job.id, "You know financial modeling."), **self.FETCH)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You know financial modeling.")
        self.assertNotContains(response, "<html")
        self.assertNotContains(response, 'id="updating"')

    @patch(CALL_AI)
    def test_ai_error_keeps_the_last_picks(self, fake_ai):
        self.get_picks(fake_ai, (self.vc_job.id, "You know financial modeling."))
        fake_ai.side_effect = AIError("down")

        response = self.client.post(self.update_url, data={"force": "1"}, **self.FETCH)

        self.assertContains(response, 'id="ai-error"')
        self.assertContains(response, "You know financial modeling.")
        self.assertNotContains(response, 'id="updating"')  # no endless spinner

    @patch(CALL_AI)
    def test_picks_are_private_to_each_user(self, fake_ai):
        self.get_picks(fake_ai, (self.vc_job.id, "You know financial modeling."))
        other = User.objects.create_user(email="other@example.com", password=PASSWORD)
        self.make_profile(user=other)
        self.client.force_login(other)
        fake_ai.reset_mock()

        response = self.client.get(self.url)

        self.assertNotContains(response, "You know financial modeling.")
        self.assertContains(response, 'data-needs-update="true"')

    @patch(CALL_AI)
    def test_deleted_job_disappears_from_saved_picks(self, fake_ai):
        self.get_picks(fake_ai, (self.vc_job.id, "You know financial modeling."), (self.pm_job.id, "Product fit."))
        self.vc_job.delete()

        response = self.client.get(self.url)

        self.assertNotContains(response, "Investment Associate")
        self.assertContains(response, "Product fit.")

    def test_update_needs_post_and_login(self):
        self.assertEqual(self.client.get(self.update_url).status_code, 405)
        self.client.logout()
        response = self.client.post(self.update_url)
        self.assertRedirects(response, f"{reverse('login')}?next={self.update_url}", fetch_redirect_response=False)

    @patch(CALL_AI)
    def test_update_without_profile_does_not_call_the_ai(self, fake_ai):
        self.profile.delete()
        response = self.client.post(self.update_url, **self.FETCH)
        fake_ai.assert_not_called()
        self.assertContains(response, 'id="needs-profile"')


class ParseRecommendationsTests(RecommendationsTestCase):
    """The AI can only point at jobs that really exist; everything else is dropped."""

    def test_unknown_job_ids_are_dropped(self):
        jobs = [self.pm_job, self.vc_job]
        results = parse_recommendations(ai_reply((99999, "Made-up job"), (self.pm_job.id, "Good fit.")), jobs)
        self.assertEqual(results, [(self.pm_job, "Good fit.")])

    def test_duplicates_and_empty_reasons_are_dropped(self):
        jobs = [self.pm_job, self.vc_job]
        reply = ai_reply((self.pm_job.id, "First."), (self.pm_job.id, "Again."), (self.vc_job.id, "  "))
        self.assertEqual(parse_recommendations(reply, jobs), [(self.pm_job, "First.")])

    def test_at_most_five(self):
        company = self.pm_job.company
        jobs = [
            Job.objects.create(company=company, title=f"Role {n}", location="Remote", posted_date=date(2026, 11, 1),
                               apply_url=f"https://example.com/{n}")
            for n in range(8)
        ]
        reply = ai_reply(*[(job.id, f"Reason {job.id}.") for job in jobs])
        self.assertEqual(len(parse_recommendations(reply, jobs)), 5)

    def test_wrong_shape_raises_ai_error(self):
        for reply in ["not json", "[]", '{"recommendations": "nope"}', '{"something_else": []}']:
            with self.subTest(reply=reply), self.assertRaises(AIError):
                parse_recommendations(reply, [self.pm_job])

    def test_long_reasons_are_cut(self):
        results = parse_recommendations(ai_reply((self.pm_job.id, "x" * 1000)), [self.pm_job])
        self.assertEqual(len(results[0][1]), 300)


@override_settings(OPENROUTER_API_KEY=FAKE_KEY, OPENROUTER_MODEL="test/model", OPENROUTER_TIMEOUT_SECONDS=7)
class CallOpenRouterTests(RecommendationsTestCase):
    """The HTTP call itself, with the network replaced by a fake (urlopen is mocked)."""

    def fake_response(self, body):
        response = MagicMock()
        response.read.return_value = json.dumps(body).encode()
        response.__enter__.return_value = response
        return response

    @patch("urllib.request.urlopen")
    def test_sends_key_model_and_structured_output_request(self, fake_urlopen):
        fake_urlopen.return_value = self.fake_response({"choices": [{"message": {"content": ai_reply()}}]})
        reply = call_openrouter(build_messages(self.make_profile(), [self.pm_job]))

        self.assertEqual(reply, ai_reply())
        request = fake_urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), f"Bearer {FAKE_KEY}")
        payload = json.loads(request.data)
        self.assertEqual(payload["model"], "test/model")
        self.assertEqual(payload["response_format"]["type"], "json_schema")
        self.assertEqual(fake_urlopen.call_args.kwargs["timeout"], 7)

    @patch("urllib.request.urlopen", side_effect=TimeoutError("timed out"))
    def test_timeout_raises_ai_error(self, fake_urlopen):
        with self.assertRaises(AIError):
            call_openrouter([{"role": "user", "content": "hi"}])

    @patch("urllib.request.urlopen")
    def test_http_error_raises_ai_error(self, fake_urlopen):
        fake_urlopen.side_effect = urllib.error.HTTPError(
            "https://openrouter.ai/api/v1/chat/completions", 401, "Unauthorized", {}, None
        )
        with self.assertRaises(AIError):
            call_openrouter([{"role": "user", "content": "hi"}])

    @patch("urllib.request.urlopen")
    def test_unexpected_response_raises_ai_error(self, fake_urlopen):
        fake_urlopen.return_value = self.fake_response({"error": {"message": "model not found"}})
        with self.assertRaises(AIError):
            call_openrouter([{"role": "user", "content": "hi"}])

    @patch("urllib.request.urlopen")
    def test_api_key_is_not_logged(self, fake_urlopen):
        fake_urlopen.side_effect = urllib.error.URLError("network down")
        with self.assertLogs("recommendations.ai", level="WARNING") as logs, self.assertRaises(AIError):
            call_openrouter([{"role": "user", "content": "hi"}])
        self.assertNotIn(FAKE_KEY, "\n".join(logs.output))


class CandidateJobsTests(RecommendationsTestCase):
    """Issue #91: the AI is shown the real open jobs that best fit the profile's chips, not just the 100 newest."""

    def setUp(self):
        super().setUp()
        Job.objects.all().delete()  # start from a known list of jobs
        self.client.force_login(self.user)
        self.profile = Profile.objects.create(
            user=self.user,
            about="Strategy work at a Series A fintech, ideally in Chicago, with equity.",
            preferred_role_types=["strategy"],
            preferred_industries=["fintech"],
            preferred_stages=["series_a"],
            preferred_locations="Chicago",
            keywords=["equity"],
        )
        other = Company.objects.create(name="Plain Corp", stage=Company.Stage.SERIES_B_PLUS, website="https://plain.com")
        fintech = Company.objects.create(name="Ledger Co", stage=Company.Stage.PRE_SEED,
                                         industry=Company.Industry.FINTECH, website="https://ledger.co")
        series_a = Company.objects.create(name="Middle Inc", stage=Company.Stage.SERIES_A, website="https://middle.io")

        def job(company, title, day, role=Job.RoleType.OTHER, location="Tokyo"):
            return Job.objects.create(company=company, title=title, location=location, role_type=role,
                                      posted_date=date(2026, 10, day), apply_url=f"https://jobs.test/{day}")

        # Older jobs that each match one preference...
        self.matches = {
            "role": job(other, "Strategy Lead", 1, role=Job.RoleType.STRATEGY),
            "industry": job(fintech, "Fintech Ops", 2),
            "stage": job(series_a, "Series A Ops", 3),
            "location": job(other, "Chicago Ops", 4, location="Chicago, IL"),
        }
        # ...and many newer jobs that match nothing.
        self.newer = [job(other, f"Newer Role {n}", 10 + n) for n in range(10)]

    def candidates(self, limit):
        from .candidates import candidate_jobs

        return candidate_jobs(self.profile, limit)

    def test_best_matches_first_then_the_newest(self):
        candidates = self.candidates(6)
        self.assertEqual(set(candidates[:4]), set(self.matches.values()))
        # Role, industry and stage (3 points each, stage since the Dec 11 UX check) come before location (2 points).
        self.assertEqual(set(candidates[:3]), {self.matches["role"], self.matches["industry"], self.matches["stage"]})
        self.assertEqual(candidates[3], self.matches["location"])
        # Filled up with the newest jobs that don't match.
        self.assertEqual(candidates[4:], [self.newer[9], self.newer[8]])

    def test_too_few_matches_fills_with_the_newest(self):
        self.profile.preferred_role_types = ["vc_investing"]
        self.profile.preferred_industries = []
        self.profile.preferred_stages = []
        self.profile.preferred_locations = "Paris"
        self.profile.keywords = []
        self.profile.save()
        self.assertEqual(self.candidates(3), [self.newer[9], self.newer[8], self.newer[7]])

    def test_keyword_counts_too(self):
        keyword_job = Job.objects.create(company=self.newer[0].company, title="Analyst", location="Tokyo",
                                         compensation="$100K + equity", posted_date=date(2026, 9, 1),
                                         apply_url="https://jobs.test/analyst")
        self.assertIn(keyword_job, self.candidates(5))

    @patch("recommendations.ai.MAX_JOBS_SENT", 4)
    @patch(CALL_AI)
    def test_the_ai_sees_the_matches_not_just_the_newest(self, fake_ai):
        fake_ai.return_value = ai_reply()
        self.client.post(self.update_url)
        prompt = fake_ai.call_args.args[0][-1]["content"]
        for job in self.matches.values():
            self.assertIn(f"id {job.id}: {job.title}", prompt)
        for job in self.newer:
            self.assertNotIn(f"id {job.id}: {job.title}", prompt)  # newer, but nothing in common with the profile

    def test_closed_jobs_are_never_candidates(self):
        self.matches["role"].is_open = False
        self.matches["role"].save()
        self.assertNotIn(self.matches["role"], self.candidates(100))


class DemoCompaniesTests(RecommendationsTestCase):
    """Issue #91: the fake demo companies (jobs/demo_data.py, example.com websites) are never shown to the AI,
    never shown as saved picks and never shown as logged-out examples. They stay in the database (issue #90)."""

    def setUp(self):
        super().setUp()
        from jobs.demo_data import load_demo_jobs

        load_demo_jobs()  # the real demo data: 10 made-up companies, 20 jobs dated in the last 30 days
        lookalike = Company.objects.create(name="Renamed Demo", website="https://renamed.example.com/")
        self.lookalike_job = Job.objects.create(company=lookalike, title="Lookalike Role", location="Remote",
                                                posted_date=date(2026, 12, 6), apply_url="https://jobs.test/lookalike")
        # Only example.com itself is fake: a real site whose address merely contains "example.com" is kept.
        real = Company.objects.create(name="Real Startup", website="https://example.com.realstartup.io")
        self.real_job = Job.objects.create(company=real, title="Real Role", location="Remote",
                                           posted_date=date(2026, 12, 5), apply_url="https://jobs.test/real")
        self.demo_jobs = list(Job.objects.filter(company__website__contains=".example.com"))
        self.assertEqual(len(self.demo_jobs), 21)  # 20 demo jobs + the lookalike

    @patch(CALL_AI)
    def test_demo_jobs_are_not_sent_to_the_ai(self, fake_ai):
        self.make_profile()
        fake_ai.return_value = ai_reply()
        self.client.force_login(self.user)
        self.client.post(self.update_url)

        prompt = fake_ai.call_args.args[0][-1]["content"]
        for job in self.demo_jobs:
            self.assertNotIn(f"id {job.id}:", prompt)
        for name in ["Lanternfish Labs", "Tidewater Ventures", "Quillstack", "Renamed Demo"]:
            self.assertNotIn(name, prompt)
        self.assertIn(f"id {self.real_job.id}: Real Role", prompt)
        self.assertIn(f"id {self.pm_job.id}: Product Manager", prompt)

    def test_real_company_sharing_a_demo_name_is_kept(self):
        from .candidates import real_open_jobs

        # A real "Quillstack" (its own website, not example.com) keeps its jobs; only example.com marks a demo company.
        Company.objects.filter(name="Quillstack").update(website="https://quillstack.io")
        real_quillstack = real_open_jobs().filter(company__name="Quillstack")
        self.assertEqual(real_quillstack.count(), 2)
        self.assertFalse(real_open_jobs().filter(company__name="Tidewater Ventures").exists())

    @patch(CALL_AI)
    def test_ai_naming_a_demo_job_is_ignored(self, fake_ai):
        self.make_profile()
        demo = self.demo_jobs[0]
        fake_ai.return_value = ai_reply((demo.id, "A made-up company."), (self.real_job.id, "A real one."))
        self.client.force_login(self.user)
        response = self.client.post(self.update_url)
        self.assertNotContains(response, "A made-up company.")
        self.assertContains(response, "A real one.")

    def test_old_picks_of_demo_jobs_are_hidden(self):
        from .models import RecommendationSet, SavedRecommendation

        self.make_profile()
        picks = RecommendationSet.objects.create(user=self.user, fingerprint="old")
        demo = Job.objects.get(company__name="Tidewater Ventures", title="Investment Associate")
        SavedRecommendation.objects.create(recommendation_set=picks, job=demo, reason="Fake fund fit.", rank=0)
        SavedRecommendation.objects.create(recommendation_set=picks, job=self.real_job, reason="Real fit.", rank=1)
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertNotContains(response, "Fake fund fit.")
        self.assertContains(response, "Real fit.")
        self.assertTrue(Job.objects.filter(pk=demo.pk).exists())  # hidden, not deleted

    def test_logged_out_examples_are_real_companies(self):
        examples = self.client.get(self.url).context["examples"]
        self.assertEqual(examples, [self.real_job, self.pm_job, self.vc_job])


class ProfileSentToTheAITests(RecommendationsTestCase):
    """Issue #91: the AI reads the profile as the student sees it now (#113): the sentence and the chips."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)

    @patch(CALL_AI)
    def test_sentence_and_every_chip_are_sent(self, fake_ai):
        Profile.objects.create(
            user=self.user,
            about="I want to be a first PM at a climate startup.",
            preferred_role_types=["product"],
            preferred_industries=["climate"],
            preferred_stages=["seed", "series_a"],
            preferred_locations="Boston, Remote",
            keywords=["first PM", "equity"],
            background="Stale background nobody can see anymore",
            skills="Stale skills nobody can see anymore",
        )
        fake_ai.return_value = ai_reply()
        self.client.post(self.update_url)

        prompt = fake_ai.call_args.args[0][-1]["content"]
        self.assertIn("I want to be a first PM at a climate startup.", prompt)
        self.assertIn("Preferred role types: Product", prompt)
        self.assertIn("Preferred industries: Climate", prompt)
        self.assertIn("Preferred company stages: Seed, Series A", prompt)
        self.assertIn("Preferred locations: Boston, Remote", prompt)
        self.assertIn("Keywords: first PM, equity", prompt)
        self.assertNotIn("Stale", prompt)

    @patch(CALL_AI)
    def test_sentence_alone_is_enough(self, fake_ai):
        Profile.objects.create(user=self.user, about="Any operations role in New York.")
        fake_ai.return_value = ai_reply()
        self.client.post(self.update_url)
        fake_ai.assert_called_once()

    @patch(CALL_AI)
    def test_chips_alone_are_enough(self, fake_ai):
        Profile.objects.create(user=self.user, keywords=["B2B"])
        fake_ai.return_value = ai_reply()
        self.client.post(self.update_url)
        fake_ai.assert_called_once()

    @patch(CALL_AI)
    def test_only_the_old_hidden_boxes_counts_as_empty(self, fake_ai):
        Profile.objects.create(user=self.user, background="Consultant", skills="Excel")
        response = self.client.post(self.update_url)
        self.assertContains(response, 'id="needs-profile"')
        fake_ai.assert_not_called()


class OldPicksAndErrorsTests(RecommendationsTestCase):
    """Issue #91: picks of closed or deleted jobs disappear; errors never crash the page or spin forever."""

    FETCH = {"HTTP_X_REQUESTED_WITH": "fetch"}

    def setUp(self):
        super().setUp()
        self.make_profile()
        self.client.force_login(self.user)

    @patch(CALL_AI)
    def test_closed_job_pick_disappears_and_picks_are_refreshed(self, fake_ai):
        fake_ai.return_value = ai_reply((self.vc_job.id, "Fund fit."), (self.pm_job.id, "Product fit."))
        self.client.post(self.update_url)
        self.vc_job.is_open = False
        self.vc_job.save()

        response = self.client.get(self.url)
        self.assertNotContains(response, "Fund fit.")
        self.assertNotContains(response, "Investment Associate")
        self.assertContains(response, "Product fit.")
        self.assertContains(response, 'data-needs-update="true"')  # the job list changed: fresh picks are fetched

    @patch(CALL_AI)
    def test_every_pick_closed_shows_the_update_spinner_not_no_matches(self, fake_ai):
        fake_ai.return_value = ai_reply((self.vc_job.id, "Fund fit."))
        self.client.post(self.update_url)
        self.vc_job.is_open = False
        self.vc_job.save()

        response = self.client.get(self.url)
        self.assertContains(response, 'id="updating"')
        self.assertNotContains(response, 'id="no-matches"')

    @override_settings(OPENROUTER_API_KEY=FAKE_KEY)
    @patch("urllib.request.urlopen", side_effect=TimeoutError("timed out"))
    def test_timeout_shows_friendly_message_without_spinner(self, fake_urlopen):
        response = self.client.post(self.update_url, **self.FETCH)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="ai-error"')
        self.assertNotContains(response, 'id="updating"')

    @patch(CALL_AI)
    def test_unknown_duplicate_and_extra_ids_are_dropped(self, fake_ai):
        extra = [
            Job.objects.create(company=self.pm_job.company, title=f"Role {n}", location="Remote",
                               role_type=Job.RoleType.PRODUCT, posted_date=date(2026, 11, 1),
                               apply_url=f"https://jobs.test/role-{n}")
            for n in range(6)
        ]
        fake_ai.return_value = ai_reply(
            (99999, "Made up."), (self.pm_job.id, "First."), (self.pm_job.id, "Again."),
            *[(job.id, f"Reason {n}.") for n, job in enumerate(extra)],
        )
        self.client.post(self.update_url)
        picks = self.client.get(self.url).context["recommendations"]
        self.assertEqual(len(picks), 5)
        self.assertEqual(picks[0], (self.pm_job, "First."))
        self.assertNotIn("Made up.", [reason for _, reason in picks])
        self.assertNotIn("Again.", [reason for _, reason in picks])

    @patch(CALL_AI, return_value='{"recommendations": [{"job_id": "oops"')
    def test_cut_off_json_shows_friendly_message(self, fake_ai):
        response = self.client.post(self.update_url, **self.FETCH)
        self.assertContains(response, 'id="ai-error"')


class QueryCountTests(RecommendationsTestCase):
    """Issue #91: the number of database queries doesn't grow with the number of jobs."""

    def setUp(self):
        super().setUp()
        self.make_profile()
        self.client.force_login(self.user)

    def add_jobs(self, count):
        """Older jobs that match nothing in the profile, so the two picked jobs stay in the AI's list."""
        company = Company.objects.create(name=f"Bulk {Company.objects.count()}", website="https://bulk.test")
        Job.objects.bulk_create(
            Job(company=company, title=f"Bulk {n}", location="Tokyo", posted_date=date(2026, 9, 1),
                apply_url=f"https://jobs.test/bulk-{company.pk}-{n}")
            for n in range(count)
        )

    def count_queries(self, method, url, data=None):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as queries:
            getattr(self.client, method)(url, data or {})
        return len(queries)

    @patch(CALL_AI)
    def test_page_and_update_queries_do_not_grow_with_the_jobs(self, fake_ai):
        fake_ai.return_value = ai_reply((self.pm_job.id, "Fit."), (self.vc_job.id, "Fit too."))
        self.client.post(self.update_url)  # the very first picks create the saved set; measure the usual case
        few_update = self.count_queries("post", self.update_url, {"force": "1"})
        few_page = self.count_queries("get", self.url)

        self.add_jobs(300)
        many_update = self.count_queries("post", self.update_url, {"force": "1"})
        many_page = self.count_queries("get", self.url)

        fake_ai.assert_called()
        self.assertEqual(len(self.client.get(self.url).context["recommendations"]), 2)
        self.assertEqual(few_page, many_page)
        self.assertEqual(few_update, many_update)
        # Session, user, profile, jobs, saved set, saved picks with their jobs, and one count for the page layout.
        self.assertLessEqual(many_page, 7)
        self.assertLessEqual(many_update, 16)  # the same, plus saving the picks in one transaction
