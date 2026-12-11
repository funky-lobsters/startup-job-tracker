"""My search (AI-personalised board): one or two sentences, read by the AI into chips the person can adjust.
OpenRouter is always mocked: no test calls the real AI."""

import json
import re
from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from jobs.matching import match, rank
from jobs.models import Company, Job
from recommendations.ai import AIError

from .models import Profile
from .understand import MAX_KEYWORDS, MAX_LOCATIONS, SCHEMA, build_messages, parse_preferences
from .views import _save_one_kind, change_chip

User = get_user_model()
PASSWORD = "s3cure-pass-123"
CALL_AI = "profiles.understand.call_openrouter"
SENTENCE = "Ex-consultant MBA. Product or strategy role at an early-stage fintech in New York, ideally with equity."
AI_REPLY = json.dumps({"role_types": ["product", "strategy"], "industries": ["fintech"],
                       "stages": ["pre_seed", "seed", "series_a"], "locations": ["New York"],
                       "keywords": ["equity"], "background": "MBA student, former consultant."})


def chip_state(response, kind, value):
    """For the chip of one option: (what tapping it does, its aria-pressed), read from the page's HTML."""
    html = response.content.decode()
    hidden = (f'<input type="hidden" name="kind" value="{kind}">'
              f'<input type="hidden" name="value" value="{value}">')
    match = re.search(r'name="action" value="(add|remove)">' + re.escape(hidden) +
                      r'\s*<button type="submit" class="toggle-chip" aria-pressed="(true|false)"', html)
    return match.groups() if match else None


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
        for kind, value in [("role", "product"), ("role", "strategy"), ("industry", "fintech"), ("stage", "seed")]:
            self.assertEqual(chip_state(page, kind, value), ("remove", "true"))  # ticked: tapping removes it
        self.assertEqual(chip_state(page, "industry", "climate"), ("add", "false"))  # shown, not ticked
        for label in ["New York", "equity"]:
            self.assertContains(page, f'aria-label="Remove {label}"')
        self.assertEqual(fake_ai.call_args.kwargs["schema"], SCHEMA)

    @patch(CALL_AI, side_effect=AIError("down"))
    def test_ai_failure_keeps_the_sentence_and_lets_you_pick_by_hand(self, fake_ai):
        self.say()
        profile = Profile.objects.get(user=self.alice)
        self.assertEqual(profile.about, SENTENCE)
        page = self.client.get(self.url)
        self.assertContains(page, "couldn&#x27;t read it right now")
        self.assertContains(page, "Nothing picked yet")
        self.assertEqual(chip_state(page, "role", "product"), ("add", "false"))  # every option there, none ticked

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


class ToggleChipTests(TestCase):
    """The "My search" groups: every option is a chip you tap on or off. Without JavaScript each tap is a normal form
    post (page reloads); the page's script sends the same form asking for JSON and swaps in the re-drawn group."""

    def setUp(self):
        self.user = User.objects.create_user(email="t@example.com", password=PASSWORD)
        self.profile = Profile.objects.create(
            user=self.user, about=SENTENCE, preferred_role_types=["product"], preferred_industries=["fintech"],
            preferred_stages=["seed"], preferred_locations="New York", keywords=["equity"])
        self.url = reverse("profiles:edit")
        self.client.force_login(self.user)

    def post(self, json=False, **data):
        headers = {"Accept": "application/json"} if json else {}
        return self.client.post(self.url, data, headers=headers)

    def fresh(self):
        return Profile.objects.get(pk=self.profile.pk)

    def test_every_option_is_a_chip_ticked_or_not(self):
        page = self.client.get(self.url)
        for kind, value, state in [("role", "product", ("remove", "true")), ("role", "vc_investing", ("add", "false")),
                                   ("industry", "fintech", ("remove", "true")), ("industry", "climate", ("add", "false")),
                                   ("stage", "seed", ("remove", "true")), ("stage", "series_b_plus", ("add", "false"))]:
            with self.subTest(kind=kind, value=value):
                self.assertEqual(chip_state(page, kind, value), state)
        for label in ["Role", "Industry", "Stage", "City", "Keywords"]:
            self.assertContains(page, f">{label}</h3>")
        self.assertContains(page, 'placeholder="e.g. Boston or Remote"')
        self.assertContains(page, 'placeholder="e.g. equity, B2B"')
        self.assertContains(page, 'id="toggle-status" role="status" aria-live="polite"')
        self.assertNotContains(page, "<select")  # no more dropdowns
        self.assertNotContains(page, "Add more")

    def test_toggle_on_and_off_with_a_normal_post(self):
        response = self.post(action="add", kind="industry", value="climate")
        self.assertRedirects(response, self.url)
        self.assertEqual(self.fresh().preferred_industries, ["fintech", "climate"])
        self.assertEqual(chip_state(self.client.get(self.url), "industry", "climate"), ("remove", "true"))
        self.post(action="remove", kind="industry", value="climate")
        self.assertEqual(self.fresh().preferred_industries, ["fintech"])
        self.assertEqual(chip_state(self.client.get(self.url), "industry", "climate"), ("add", "false"))

    def test_json_answer_for_the_script(self):
        response = self.post(json=True, action="add", kind="stage", value="series_a")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/json")
        answer = response.json()
        self.assertEqual(answer["changed"], True)
        self.assertEqual(answer["message"], "Added Series A")
        self.assertIn('id="toggle-stage"', answer["html"])
        self.assertIn('name="csrfmiddlewaretoken"', answer["html"])  # the new chips can be posted again
        self.assertEqual(chip_state(response_of(answer["html"]), "stage", "series_a"), ("remove", "true"))
        self.assertEqual(self.fresh().preferred_stages, ["seed", "series_a"])

        answer = self.post(json=True, action="remove", kind="stage", value="seed").json()
        self.assertEqual((answer["changed"], answer["message"]), (True, "Removed Seed"))
        self.assertEqual(self.fresh().preferred_stages, ["series_a"])

        answer = self.post(json=True, action="add", kind="location", value="  Boston ").json()
        self.assertEqual(answer["message"], "Added Boston")
        self.assertIn('aria-label="Remove Boston"', answer["html"])
        self.assertEqual(self.fresh().preferred_locations, "New York, Boston")

        answer = self.post(json=True, action="add", kind="keyword", value="EQUITY").json()
        self.assertEqual((answer["changed"], answer["message"]), (False, "EQUITY is already in your search"))

    def test_unknown_kinds_and_values_are_ignored(self):
        before = (self.profile.preferred_role_types, self.profile.preferred_industries, self.profile.preferred_stages)
        self.post(action="add", kind="industry", value="space-mining")
        self.post(action="add", kind="role", value="astronaut")
        self.post(action="add", kind="salary", value="1000000")
        self.post(action="add", kind="location", value="   ")
        answer = self.post(json=True, action="add", kind="stage", value="ipo").json()
        self.assertEqual((answer["changed"], answer["message"]), (False, ""))
        self.assertEqual(self.post(json=True, action="add", kind="salary", value="1").status_code, 400)
        profile = self.fresh()
        self.assertEqual((profile.preferred_role_types, profile.preferred_industries, profile.preferred_stages), before)
        self.assertEqual((profile.preferred_locations, profile.keywords), ("New York", ["equity"]))

    def test_limits_are_kept(self):
        for i in range(MAX_LOCATIONS + 2):
            self.post(action="add", kind="location", value=f"City {i}")
        for i in range(MAX_KEYWORDS + 2):
            self.post(action="add", kind="keyword", value=f"word {i}")
        self.post(action="add", kind="keyword", value="x" * 100)
        profile = self.fresh()
        self.assertEqual(len(profile.location_list()), MAX_LOCATIONS)
        self.assertEqual(len(profile.keywords), MAX_KEYWORDS)
        answer = self.post(json=True, action="add", kind="location", value="Paris").json()
        self.assertEqual(answer["changed"], False)
        self.assertEqual(answer["message"], f"You can add up to {MAX_LOCATIONS} cities. Remove one to add another.")
        self.assertNotIn('name="value" maxlength', answer["html"])  # the box is gone while the list is full
        page = self.client.get(self.url)
        self.assertContains(page, "That&rsquo;s the most we keep", count=2)
        self.post(action="add", kind="keyword", value="one more")  # without JavaScript: said after the reload
        self.assertContains(self.client.get(self.url), "You can add up to 6 keywords")
        self.post(action="remove", kind="keyword", value="word 0")
        self.post(action="add", kind="keyword", value="b2b")
        self.assertIn("b2b", self.fresh().keywords)

    def test_filling_a_group_is_announced(self):
        for i in range(MAX_LOCATIONS - 2):  # New York is already there
            self.post(action="add", kind="location", value=f"City {i}")
        answer = self.post(json=True, action="add", kind="location", value="Austin").json()
        self.assertEqual(answer["changed"], True)
        self.assertEqual(answer["message"], "Added Austin. That’s the most we keep. Remove one to add another.")
        self.assertNotIn('name="value" maxlength', answer["html"])  # the text box disappears ...
        self.assertIn("That&rsquo;s the most we keep", answer["html"])  # ... and the note replaces it
        answer = self.post(json=True, action="remove", kind="location", value="Austin").json()
        self.assertEqual(answer["message"], "Removed Austin")
        self.assertIn('id="toggle-location-input"', answer["html"])

    def test_two_saves_at_once_on_different_groups_both_stick(self):
        """Render runs 2 workers: a Role tap and a Stage tap can each load the profile before the other saves.
        Each request saves only its own field, so neither wipes out the other."""
        first, second = self.fresh(), self.fresh()  # both loaded before either saves
        self.assertTrue(change_chip(first, "add", "role", "operations"))
        _save_one_kind(first, "role")
        self.assertTrue(change_chip(second, "add", "stage", "series_a"))
        _save_one_kind(second, "stage")
        third = self.fresh()
        self.assertTrue(change_chip(third, "add", "location", "Boston"))
        _save_one_kind(third, "location")
        stale = Profile.objects.get(pk=self.profile.pk)
        Profile.objects.filter(pk=self.profile.pk).update(keywords=["equity", "B2B"])  # saved meanwhile elsewhere
        self.assertTrue(change_chip(stale, "add", "industry", "climate"))
        _save_one_kind(stale, "industry")
        profile = self.fresh()
        self.assertEqual(profile.preferred_role_types, ["product", "operations"])
        self.assertEqual(profile.preferred_stages, ["seed", "series_a"])
        self.assertEqual(profile.preferred_locations, "New York, Boston")
        self.assertEqual(profile.preferred_industries, ["fintech", "climate"])
        self.assertEqual(profile.keywords, ["equity", "B2B"])

    def test_first_chip_ever_creates_the_profile(self):
        newcomer = User.objects.create_user(email="new@example.com", password=PASSWORD)
        self.client.force_login(newcomer)
        answer = self.post(json=True, action="add", kind="role", value="product").json()
        self.assertEqual(answer["message"], "Added Product")
        self.assertEqual(Profile.objects.get(user=newcomer).preferred_role_types, ["product"])

    def test_each_chip_list_is_named_after_its_group(self):
        page = self.client.get(self.url)
        for kind, label in [("role", "Role"), ("industry", "Industry"), ("stage", "Stage"), ("location", "City"),
                            ("keyword", "Keywords")]:
            self.assertContains(page, f'<h3 class="toggle-label" id="toggle-{kind}-label">{label}</h3>')
            self.assertContains(page, f'<ul class="toggle-chips" aria-labelledby="toggle-{kind}-label">')

    def test_script_waits_for_each_save_and_leaves_focus_alone_if_you_moved_on(self):
        html = self.client.get(self.url).content.decode()
        self.assertIn('groups.setAttribute("data-busy", "")', html)  # one save at a time for the whole page
        self.assertIn('if (groups.hasAttribute("data-busy")) return;', html)
        self.assertNotIn('setAttribute("aria-busy"', html)  # Pico would draw a spinner into the grid
        self.assertIn("group.contains(active)", html)
        self.assertIn("if (restore) {", html)

    def test_page_works_with_no_chips(self):
        Profile.objects.filter(pk=self.profile.pk).update(
            preferred_role_types=[], preferred_industries=[], preferred_stages=[], preferred_locations="", keywords=[])
        page = self.client.get(self.url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Nothing picked yet")
        self.assertNotContains(page, 'aria-pressed="true"')
        self.assertContains(page, 'aria-pressed="false"', count=8 + 10 + 4)  # every role (8 since #95), industry and stage
        self.assertContains(page, 'id="toggle-location-input"')
        self.assertContains(page, 'id="toggle-keyword-input"')
        self.post(action="add", kind="role", value="operations")
        self.assertEqual(self.fresh().preferred_role_types, ["operations"])

    def test_csrf_token_is_required(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        for headers in ({}, {"Accept": "application/json"}):
            with self.subTest(headers=headers):
                response = client.post(self.url, {"action": "add", "kind": "industry", "value": "climate"}, headers=headers)
                self.assertEqual(response.status_code, 403)
        self.assertEqual(self.fresh().preferred_industries, ["fintech"])
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', client.get(self.url).content.decode())[1]
        response = client.post(self.url, {"action": "add", "kind": "industry", "value": "climate",
                                          "csrfmiddlewaretoken": token}, headers={"Accept": "application/json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.fresh().preferred_industries, ["fintech", "climate"])

    def test_logged_out_json_request_is_sent_to_login(self):
        self.client.logout()
        response = self.post(json=True, action="add", kind="industry", value="climate")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.fresh().preferred_industries, ["fintech"])


def response_of(html):
    """Wrap a bit of HTML so chip_state can read it."""
    class Page:
        content = html.encode()
    return Page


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
        self.assertEqual(score, 3 + 3 + 3 + 2 + 1)
        self.assertEqual(match(self.mid, self.profile)[1], ["Product", "Remote"])
        self.assertEqual(match(self.none, self.profile), (0, []))

    def test_rank_best_first(self):
        ranked = rank([self.none, self.mid, self.best], self.profile)
        self.assertEqual([job for job, _, _ in ranked], [self.best, self.mid, self.none])

    def test_jobs_page_for_you_first_with_reasons_and_all_jobs_tab(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("jobs:list"))
        self.assertEqual(response.context["view"], "for-you")
        self.assertEqual([job for job, *_ in response.context["rows"]], [self.best, self.mid, self.none])
        # Phones: one short line without the city (it's on the card); laptops: the matching tags are green.
        self.assertContains(response, "Product · Fintech · Seed · equity</p>")
        self.assertContains(response, 'title="Matches your search: Product · Fintech · Seed · New York · equity"')
        self.assertNotContains(response, "Matches you:")
        self.assertContains(response, 'class="tag tag-industry tag-match"')
        self.assertEqual(response.content.decode().count("tag-match"), 4 + 2)  # best: industry, stage, role, city; mid: role, Remote
        self.assertContains(response, "2 matches")
        all_jobs = self.client.get(reverse("jobs:list") + "?view=all")
        self.assertEqual([job for job, *_ in all_jobs.context["rows"]], [self.none, self.mid, self.best])  # newest first
        self.assertContains(all_jobs, 'name="view" value="all"')  # filters keep the All jobs view

    def test_without_a_search_the_jobs_page_invites_you(self):
        other = User.objects.create_user(email="new@example.com", password=PASSWORD)
        self.client.force_login(other)
        response = self.client.get(reverse("jobs:list"))
        self.assertEqual(response.context["view"], "all")
        self.assertContains(response, "Tell us what you&rsquo;re looking for")
        self.assertNotContains(response, "Matches you")
        self.assertNotContains(response, "tag-match")

    def test_early_stage_beats_a_big_company_that_only_shares_the_city(self):
        # Dec 11 UX check: with Seed picked, a seed-stage job in another city ranks above a Series B+ one in New York.
        big = Company.objects.create(name="Bigfin", industry="fintech", stage="series_b_plus")
        city_only = Job.objects.create(company=big, title="Product Ops", role_type="product", location="New York, NY",
                                       posted_date=date(2026, 11, 9), apply_url="https://x.example/big")
        seed = Company.objects.create(name="Seedfin", industry="fintech", stage="seed")
        stage_only = Job.objects.create(company=seed, title="Product Associate", role_type="product",
                                        location="Austin, TX", posted_date=date(2026, 11, 8), apply_url="https://x.example/s")
        ranked = [job for job, _, _ in rank([city_only, stage_only], self.profile)]
        self.assertEqual(ranked, [stage_only, city_only])

    def test_job_page_says_how_it_matches(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("jobs:detail", args=[self.best.pk]))
        self.assertContains(response, "Matches your search: Product · Fintech · Seed · New York · equity")
        self.assertNotContains(self.client.get(reverse("jobs:detail", args=[self.none.pk])), "Matches your search")


BANNER = "Tell us what you&rsquo;re looking for to see your best matches first"
PICK_BANNER = "Pick a few preferences to see your best matches first"


class SearchBannerTests(TestCase):
    """Issue #131: until students say what they're looking for, Home and Jobs invite them to (one banner per page)."""

    def setUp(self):
        self.user = User.objects.create_user(email="new@example.com", password=PASSWORD)
        company = Company.objects.create(name="Acme", industry=Company.Industry.FINTECH)
        Job.objects.create(company=company, title="Product Lead", role_type=Job.RoleType.PRODUCT,
                           location="New York", posted_date=date(2026, 11, 1), apply_url="https://example.com/1")
        self.pages = [reverse("home"), reverse("jobs:list")]

    def assert_banner(self, shown, text=BANNER):
        for url in self.pages:
            with self.subTest(url=url):
                response = self.client.get(url)
                for wording in (BANNER, PICK_BANNER):
                    if shown and wording == text:
                        self.assertContains(response, wording, count=1)
                    else:
                        self.assertNotContains(response, wording)
                if shown:
                    self.assertContains(response, f'href="{reverse("profiles:edit")}"')
                self.assertContains(response, "personalise-hint", count=1 if shown else 0)  # never a second nudge

    def test_logged_out_visitors_see_no_banner(self):
        self.assert_banner(shown=False)

    def test_shown_without_a_profile(self):
        self.client.force_login(self.user)
        self.assert_banner(shown=True)

    def test_shown_with_an_empty_profile(self):
        Profile.objects.create(user=self.user, background="MBA student")  # saved, but no sentence and no chips
        self.client.force_login(self.user)
        self.assert_banner(shown=True)

    def test_a_sentence_without_chips_asks_them_to_pick_some(self):
        # The AI couldn't read the sentence (or found nothing), or they removed every chip: nothing to match yet.
        Profile.objects.create(user=self.user, about=SENTENCE)
        self.client.force_login(self.user)
        self.assert_banner(shown=True, text=PICK_BANNER)
        self.assertNotContains(self.client.get(reverse("jobs:list")), "My search")  # no tabs: one nudge only

    def test_hidden_once_they_wrote_a_sentence_and_have_chips(self):
        Profile.objects.create(user=self.user, about=SENTENCE, preferred_role_types=["product"])
        self.client.force_login(self.user)
        self.assert_banner(shown=False)

    def test_the_banner_never_adds_a_query(self):
        """Home and Jobs make the same number of queries whichever banner shows (none, "tell us" or "pick")."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        def queries(url):
            with CaptureQueriesContext(connection) as captured:
                self.client.get(url)
            return len(captured)

        self.client.force_login(self.user)
        for url in self.pages:
            with self.subTest(url=url):
                Profile.objects.filter(user=self.user).delete()
                no_profile = queries(url)  # "Tell us what you're looking for"
                profile = Profile.objects.create(user=self.user, about=SENTENCE)
                self.assertEqual(queries(url), no_profile)  # "Pick a few preferences"
                if url == reverse("home"):  # Jobs ranks and draws matches once there are chips: other queries
                    profile.preferred_role_types = ["product"]
                    profile.save()
                    self.assertEqual(queries(url), no_profile)  # no banner

    def test_hidden_once_they_picked_any_chip(self):
        Profile.objects.create(user=self.user, preferred_locations="Boston")
        self.client.force_login(self.user)
        self.assert_banner(shown=False)
        self.assertContains(self.client.get(reverse("jobs:list")), "My search")  # the personalised tabs instead

    def test_skip_link_only_on_the_first_question(self):
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse("profiles:edit")), "Skip for now")
        Profile.objects.create(user=self.user, about=SENTENCE)
        self.assertNotContains(self.client.get(reverse("profiles:edit") + "?edit=1"), "Skip for now")
