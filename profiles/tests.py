"""My search (AI-personalised board): one or two sentences, read by the AI into chips the person can adjust.
OpenRouter is always mocked: no test calls the real AI."""

import json
from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from jobs.matching import match, rank
from jobs.models import Company, Job
from recommendations.ai import AIError

from .models import Profile
from .understand import SCHEMA, build_messages, parse_preferences

User = get_user_model()
PASSWORD = "s3cure-pass-123"
CALL_AI = "profiles.understand.call_openrouter"
SENTENCE = "Ex-consultant MBA. Product or strategy role at an early-stage fintech in New York, ideally with equity."
AI_REPLY = json.dumps({"role_types": ["product", "strategy"], "industries": ["fintech"],
                       "stages": ["pre_seed", "seed", "series_a"], "locations": ["New York"],
                       "keywords": ["equity"], "background": "MBA student, former consultant."})


class ProfilePageTests(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user(email="alice@example.com", password=PASSWORD)
        self.bob = User.objects.create_user(email="bob@example.com", password=PASSWORD)
        self.url = reverse("profiles:edit")
        self.client.force_login(self.alice)

    def say(self, about=SENTENCE):
        return self.client.post(self.url, {"action": "understand", "about": about})

    def test_url_is_profile(self):
        self.assertEqual(self.url, "/profile/")

    def test_logged_out_visitor_is_sent_to_login(self):
        self.client.logout()
        self.assertRedirects(self.client.get(self.url), f"{reverse('login')}?next=/profile/")

    def test_first_visit_asks_one_question(self):
        response = self.client.get(self.url)
        self.assertContains(response, "In a sentence or two, what are you looking for?")
        self.assertContains(response, 'name="about"')
        self.assertNotContains(response, "Your search")

    @patch(CALL_AI, return_value=AI_REPLY)
    def test_sentence_becomes_chips(self, fake_ai):
        response = self.say()
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        profile = Profile.objects.get(user=self.alice)
        self.assertEqual(profile.about, SENTENCE)
        self.assertEqual(profile.preferred_role_types, ["product", "strategy"])
        self.assertEqual(profile.preferred_industries, ["fintech"])
        self.assertEqual(profile.preferred_stages, ["pre_seed", "seed", "series_a"])
        self.assertEqual(profile.preferred_locations, "New York")
        self.assertEqual(profile.keywords, ["equity"])
        self.assertIsNotNone(profile.understood_at)
        page = self.client.get(self.url)
        self.assertContains(page, "Your job board is now personalised.")
        self.assertContains(page, "Your search")
        for label in ["Product", "Strategy", "Fintech", "Seed", "New York", "equity"]:
            self.assertContains(page, f"<span>{label}</span>", html=True)
        self.assertEqual(fake_ai.call_args.kwargs["schema"], SCHEMA)

    @patch(CALL_AI, side_effect=AIError("down"))
    def test_ai_failure_keeps_the_sentence_and_lets_you_pick_by_hand(self, fake_ai):
        self.say()
        profile = Profile.objects.get(user=self.alice)
        self.assertEqual(profile.about, SENTENCE)
        page = self.client.get(self.url)
        self.assertContains(page, "couldn&#x27;t read it right now")
        self.assertContains(page, "Add more")

    @patch(CALL_AI)
    def test_too_short_is_refused_without_calling_the_ai(self, fake_ai):
        self.say("PM")
        fake_ai.assert_not_called()
        self.assertContains(self.client.get(self.url), "a sentence or two is perfect")

    @patch(CALL_AI, return_value=AI_REPLY)
    def test_remove_and_add_chips(self, fake_ai):
        self.say()
        post = lambda **data: self.client.post(self.url, data)
        post(action="remove", kind="role", value="strategy")
        post(action="add", kind="industry", value="climate")
        post(action="add", kind="industry", value="space-mining")  # not one of ours: ignored
        post(action="add", kind="location", value="Remote")
        post(action="remove", kind="keyword", value="equity")
        post(action="add", kind="keyword", value="B2B")
        profile = Profile.objects.get(user=self.alice)
        self.assertEqual(profile.preferred_role_types, ["product"])
        self.assertEqual(profile.preferred_industries, ["fintech", "climate"])
        self.assertEqual(profile.preferred_locations, "New York, Remote")
        self.assertEqual(profile.keywords, ["B2B"])

    @patch(CALL_AI, return_value=AI_REPLY)
    def test_rewrite_asks_again_with_the_old_sentence(self, fake_ai):
        self.say()
        response = self.client.post(self.url, {"action": "restart"})
        self.assertRedirects(response, f"{self.url}?edit=1")
        page = self.client.get(f"{self.url}?edit=1")
        self.assertContains(page, "In a sentence or two")
        self.assertContains(page, SENTENCE)

    @patch(CALL_AI, return_value=AI_REPLY)
    def test_another_user_never_sees_or_changes_my_search(self, fake_ai):
        self.say()
        self.client.force_login(self.bob)
        self.assertNotContains(self.client.get(self.url), SENTENCE, status_code=200)
        self.client.post(self.url, {"action": "remove", "kind": "role", "value": "product"})
        self.assertEqual(Profile.objects.get(user=self.alice).preferred_role_types, ["product", "strategy"])

    def test_profile_link_in_navigation_when_logged_in(self):
        self.assertContains(self.client.get(reverse("jobs:list")), f'href="{self.url}"')


class ParsePreferencesTests(SimpleTestCase):
    def test_keeps_only_our_values_in_our_order(self):
        prefs = parse_preferences(json.dumps({
            "role_types": ["strategy", "astronaut", "product", "product"], "industries": ["climate", "space"],
            "stages": ["seed", "ipo"], "locations": ["New York", "new york", "Boston", "", "A", "B", "C", "D"],
            "keywords": ["equity"] * 3 + ["x" * 100], "background": "MBA",
        }))
        self.assertEqual(prefs["role_types"], ["product", "strategy"])
        self.assertEqual(prefs["industries"], ["climate"])
        self.assertEqual(prefs["stages"], ["seed"])
        self.assertEqual(prefs["locations"], ["New York", "Boston", "A", "B", "C"])
        self.assertEqual(prefs["keywords"], ["equity", "x" * 30])

    def test_bad_reply_is_an_ai_error(self):
        for reply in ["nope", "[]", "42"]:
            with self.subTest(reply=reply), self.assertRaises(AIError):
                parse_preferences(reply)

    def test_schema_lists_the_allowed_values(self):
        props = SCHEMA["schema"]["properties"]
        self.assertIn("vc_investing", props["role_types"]["items"]["enum"])
        self.assertIn("fintech", props["industries"]["items"]["enum"])
        self.assertIn(SENTENCE[:20], build_messages(SENTENCE)[-1]["content"])


class MatchingTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="m@example.com", password=PASSWORD)
        self.profile = Profile.objects.create(
            user=self.user, about=SENTENCE, preferred_role_types=["product"], preferred_industries=["fintech"],
            preferred_stages=["seed"], preferred_locations="New York, Remote", keywords=["equity"])
        fin = Company.objects.create(name="Ramp", industry="fintech", stage="seed", description="Cards with equity")
        other = Company.objects.create(name="Bigco", industry="health", stage="series_b_plus")
        mk = lambda c, t, r, l, d: Job.objects.create(company=c, title=t, role_type=r, location=l,
                                                      posted_date=date(2026, 11, d), apply_url=f"https://x.example/{t}")
        self.best = mk(fin, "Product Manager", "product", "New York, NY", 1)
        self.mid = mk(other, "Product Lead", "product", "Remote - US", 2)
        self.none = mk(other, "Office Manager", "other", "Austin, TX", 3)

    def test_reasons(self):
        score, reasons = match(self.best, self.profile)
        self.assertEqual(reasons, ["Product", "Fintech", "Seed", "New York", "equity"])
        self.assertEqual(score, 3 + 3 + 2 + 2 + 1)
        self.assertEqual(match(self.mid, self.profile)[1], ["Product", "Remote"])
        self.assertEqual(match(self.none, self.profile), (0, []))

    def test_rank_best_first(self):
        ranked = rank([self.none, self.mid, self.best], self.profile)
        self.assertEqual([job for job, _, _ in ranked], [self.best, self.mid, self.none])

    def test_jobs_page_for_you_first_with_reasons_and_all_jobs_tab(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("jobs:list"))
        self.assertEqual(response.context["view"], "for-you")
        self.assertEqual([job for job, _ in response.context["rows"]], [self.best, self.mid, self.none])
        self.assertContains(response, "Matches you: Product · Fintech · Seed · New York · equity")
        self.assertContains(response, "2 matches")
        all_jobs = self.client.get(reverse("jobs:list") + "?view=all")
        self.assertEqual([job for job, _ in all_jobs.context["rows"]], [self.none, self.mid, self.best])  # newest first
        self.assertContains(all_jobs, 'name="view" value="all"')  # filters keep the All jobs view

    def test_without_a_search_the_jobs_page_invites_you(self):
        other = User.objects.create_user(email="new@example.com", password=PASSWORD)
        self.client.force_login(other)
        response = self.client.get(reverse("jobs:list"))
        self.assertEqual(response.context["view"], "all")
        self.assertContains(response, "Tell us what you&rsquo;re looking for")
        self.assertNotContains(response, "Matches you")

    def test_job_page_says_how_it_matches(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("jobs:detail", args=[self.best.pk]))
        self.assertContains(response, "Matches your search: Product · Fintech · Seed · New York · equity")
        self.assertNotContains(self.client.get(reverse("jobs:detail", args=[self.none.pk])), "Matches your search")
