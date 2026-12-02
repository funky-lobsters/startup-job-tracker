"""'At a glance' job page: safe descriptions, more details from the job boards, and the AI summary.
No test calls the real AI or a real job board: OpenRouter is replaced by a fake (`call_openrouter` is mocked)."""

import json
from datetime import date
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from recommendations.ai import AIError

from .glance import SCHEMA, build_messages, glance_is_current, make_glance, needs_glance, parse_glance
from .html_clean import clean_html, to_text
from .job_boards import parse_feed
from .models import Company, Job

User = get_user_model()
CALL_AI = "jobs.glance.call_openrouter"
FAKE_KEY = "sk-or-v1-test-key-not-real"

GOOD_REPLY = json.dumps({
    "what_youll_do": ["Own the bill-pay roadmap", "Work with design and engineering", "Talk to finance teams weekly"],
    "must_haves": ["3+ years in product", "Comfortable with SQL"],
    "nice_to_haves": ["Fintech background"],
    "pay_and_perks": "$160K – $190K, equity, hybrid",
    "good_fit_if": "You come from consulting or ops and want to move into product.",
})
DESCRIPTION = ("<h2>About the role</h2><p>You will own our bill pay product.</p>"
               "<h2>What you bring</h2><ul><li>3+ years in product</li><li>SQL</li></ul>")


class CleanHtmlTests(SimpleTestCase):
    def test_keeps_headings_paragraphs_lists_and_bold(self):
        out = clean_html("<h2>Role</h2><p>Hello <b>world</b></p><ul><li>One</li></ul>")
        self.assertEqual(out, "<h3>Role</h3><p>Hello <strong>world</strong></p><ul><li>One</li></ul>")

    def test_removes_scripts_styles_attributes_links_and_images(self):
        raw = ('<p onclick="steal()" style="color:red">Hi<script>alert(1)</script></p>'
               '<style>body{display:none}</style><a href="javascript:evil()">link</a><img src=x onerror=alert(1)>')
        out = clean_html(raw)
        for bad in ["script", "alert", "onclick", "style", "href", "javascript", "<img", "onerror", "<a"]:
            self.assertNotIn(bad, out)
        self.assertIn("Hi", out)
        self.assertIn("link", out)  # the link text stays, the link itself is dropped

    def test_text_is_escaped(self):
        self.assertEqual(clean_html("<p>5 &lt; 6 &amp; 7</p>"), "<p>5 &lt; 6 &amp; 7</p>")

    def test_greenhouse_escaped_html_is_read(self):
        self.assertEqual(clean_html("&lt;p&gt;Hello&lt;/p&gt;"), "<p>Hello</p>")
        self.assertNotIn("<script", clean_html("&lt;script&gt;alert(1)&lt;/script&gt;&lt;p&gt;ok&lt;/p&gt;"))

    def test_unclosed_and_empty(self):
        self.assertEqual(clean_html("<p>Open<ul><li>item"), "<p>Open</p><ul><li>item</li></ul>")
        self.assertEqual(clean_html(""), "")
        self.assertEqual(clean_html("<p>  </p><script>x</script>"), "")

    def test_to_text_for_the_ai(self):
        text = to_text(clean_html(DESCRIPTION))
        self.assertIn("About the role", text)
        self.assertIn("- 3+ years in product", text)
        self.assertNotIn("<", text)


class FeedDetailsTests(SimpleTestCase):
    """The import now also reads the description, employment type, work type and pay from each board."""

    def test_ashby(self):
        data = {"jobs": [{"title": "PM", "jobUrl": "https://jobs.ashbyhq.com/acme/1", "location": "New York",
                          "publishedAt": "2026-11-30T10:00:00Z", "descriptionHtml": "<p>Build things</p>",
                          "employmentType": "FullTime", "workplaceType": "Hybrid",
                          "compensation": {"compensationTierSummary": "$160K – $190K • Offers Equity"}}]}
        p = parse_feed(Job.Source.ASHBY, data)[0]
        self.assertEqual((p.description, p.employment_type, p.workplace_type, p.compensation),
                         ("<p>Build things</p>", "Full time", "Hybrid", "$160K – $190K • Offers Equity"))

    def test_lever(self):
        data = [{"text": "Strategy Lead", "hostedUrl": "https://jobs.lever.co/acme/1", "createdAt": 1764000000000,
                 "categories": {"location": "Boston", "commitment": "Full-time"}, "workplaceType": "onsite",
                 "description": "<div>Intro</div>", "lists": [{"text": "What you'll do", "content": "<li>Plan</li>"}],
                 "salaryRange": {"min": 120000, "max": 150000, "currency": "USD", "interval": "per-year-salary"}}]
        p = parse_feed(Job.Source.LEVER, data)[0]
        self.assertEqual(p.description, "<p>Intro</p><h3>What you&#x27;ll do</h3><ul><li>Plan</li></ul>".replace("&#x27;", "'"))
        self.assertEqual((p.employment_type, p.workplace_type, p.compensation),
                         ("Full time", "On-site", "$120K – $150K a year"))

    def test_greenhouse(self):
        data = {"jobs": [{"title": "Chief of Staff", "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
                          "location": {"name": "Remote - US"}, "updated_at": "2026-11-30T10:00:00-05:00",
                          "content": "&lt;p&gt;Help the CEO&lt;/p&gt;"}]}
        p = parse_feed(Job.Source.GREENHOUSE, data)[0]
        self.assertEqual((p.description, p.workplace_type), ("<p>Help the CEO</p>", "Remote"))

    def test_missing_details_are_blank_not_errors(self):
        data = {"jobs": [{"title": "PM", "jobUrl": "https://jobs.ashbyhq.com/acme/1"}]}
        p = parse_feed(Job.Source.ASHBY, data)[0]
        self.assertEqual((p.description, p.employment_type, p.workplace_type, p.compensation), ("", "", "", ""))


class GlanceTestCase(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name="Ramp", description="Corporate cards and spend management.")
        self.job = Job.objects.create(
            company=self.company, title="Product Manager, Bill Pay", location="New York, NY",
            role_type=Job.RoleType.PRODUCT, posted_date=date(2026, 11, 30), apply_url="https://jobs.ashbyhq.com/ramp/1",
            source=Job.Source.ASHBY, description=clean_html(DESCRIPTION), employment_type="Full time",
            workplace_type="Hybrid", compensation="$160K – $190K • Offers Equity",
        )
        self.url = reverse("jobs:detail", args=[self.job.pk])


class ParseGlanceTests(SimpleTestCase):
    def test_good_reply(self):
        glance = parse_glance(GOOD_REPLY)
        self.assertEqual(len(glance["what_youll_do"]), 3)
        self.assertEqual(glance["nice_to_haves"], ["Fintech background"])

    def test_too_many_and_too_long_bullets_are_trimmed(self):
        reply = json.dumps({"what_youll_do": ["x" * 500] * 9, "must_haves": ["Ok"], "nice_to_haves": [],
                            "pay_and_perks": "", "good_fit_if": ""})
        glance = parse_glance(reply)
        self.assertEqual(len(glance["what_youll_do"]), 4)
        self.assertEqual(len(glance["what_youll_do"][0]), 160)

    def test_bad_replies_raise_ai_error(self):
        for reply in ["not json", "[]", json.dumps({"what_youll_do": [], "must_haves": []}), json.dumps({"x": 1})]:
            with self.subTest(reply=reply), self.assertRaises(AIError):
                parse_glance(reply)

    def test_schema_asks_for_exactly_the_sections(self):
        self.assertEqual(SCHEMA["schema"]["required"],
                         ["what_youll_do", "must_haves", "nice_to_haves", "pay_and_perks", "good_fit_if"])


@override_settings(OPENROUTER_API_KEY=FAKE_KEY)
class MakeGlanceTests(GlanceTestCase):
    @patch(CALL_AI, return_value=GOOD_REPLY)
    def test_saved_once_and_reused(self, fake_ai):
        make_glance(self.job)
        self.job.refresh_from_db()
        self.assertTrue(glance_is_current(self.job))
        self.assertFalse(needs_glance(self.job))
        self.assertEqual(fake_ai.call_args.kwargs["schema"], SCHEMA)

    @patch(CALL_AI, return_value=GOOD_REPLY)
    def test_changed_description_needs_a_new_summary(self, fake_ai):
        make_glance(self.job)
        self.job.description = "<p>Completely different role now.</p>"
        self.assertTrue(needs_glance(self.job))

    def test_prompt_has_the_facts_and_the_description_as_text(self):
        prompt = build_messages(self.job)[-1]["content"]
        for text in ["Product Manager, Bill Pay", "Ramp", "Hybrid", "$160K", "- 3+ years in product"]:
            self.assertIn(text, prompt)
        self.assertNotIn("<li>", prompt)

    @patch(CALL_AI, side_effect=AIError("down"))
    def test_ai_failure_leaves_the_job_unchanged(self, fake_ai):
        with self.assertRaises(AIError):
            make_glance(self.job)
        self.job.refresh_from_db()
        self.assertIsNone(self.job.glance)


class JobPageGlanceTests(GlanceTestCase):
    def test_full_description_is_shown_and_cleaned(self):
        Job.objects.filter(pk=self.job.pk).update(description="<p>Safe</p><script>alert(1)</script>")
        html = self.client.get(self.url).content.decode()
        self.assertIn("Read the full description", html)
        self.assertIn('<div class="description-body"><p>Safe</p></div>', html)
        self.assertNotIn("alert(1)", html)

    def test_key_facts_row(self):
        html = self.client.get(self.url).content.decode()
        for label, value in [("Work type", "Hybrid"), ("Employment", "Full time")]:
            self.assertIn(f"<dt>{label}</dt><dd>{value}</dd>", html)
        self.assertIn("$160K – $190K • Offers Equity", html)

    @patch(CALL_AI)
    def test_saved_summary_shows_without_calling_the_ai(self, fake_ai):
        with override_settings(OPENROUTER_API_KEY=FAKE_KEY):
            fake_ai.return_value = GOOD_REPLY
            make_glance(self.job)
            fake_ai.reset_mock()
            response = self.client.get(self.url)
        fake_ai.assert_not_called()
        self.assertContains(response, "At a glance")
        self.assertContains(response, "Own the bill-pay roadmap")
        self.assertContains(response, "Must-haves")
        self.assertNotContains(response, "data-glance-url")
        self.assertContains(response, '<details class="full-description">')  # folded when the summary is there

    @override_settings(OPENROUTER_API_KEY=FAKE_KEY)
    @patch(CALL_AI)
    def test_first_visit_asks_in_the_background_and_never_waits(self, fake_ai):
        response = self.client.get(self.url)
        fake_ai.assert_not_called()  # the page itself never calls the AI
        self.assertContains(response, f'data-glance-url="{reverse("jobs:glance", args=[self.job.pk])}"')
        self.assertContains(response, "Summarising this job")
        self.assertContains(response, '<details class="full-description" open>')

    def test_no_summary_box_without_the_ai_key(self):
        html = self.client.get(self.url).content.decode()
        self.assertNotIn("data-glance-url", html)
        self.assertNotIn("Summarising this job", html)

    def test_jobs_without_a_description_keep_about_the_job(self):
        Job.objects.filter(pk=self.job.pk).update(description="")
        html = self.client.get(self.url).content.decode()
        self.assertIn("<h2>About the job</h2>", html)
        self.assertNotIn('id="glance"', html)


@override_settings(OPENROUTER_API_KEY=FAKE_KEY)
class GlanceEndpointTests(GlanceTestCase):
    def post(self):
        return self.client.post(reverse("jobs:glance", args=[self.job.pk]))

    @patch(CALL_AI, return_value=GOOD_REPLY)
    def test_makes_saves_and_returns_the_summary(self, fake_ai):
        response = self.post()
        self.assertContains(response, "Own the bill-pay roadmap")
        self.post()
        fake_ai.assert_called_once()  # second time: the saved summary, no new AI call

    @patch(CALL_AI, side_effect=AIError("down"))
    def test_ai_error_gives_a_friendly_message(self, fake_ai):
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "couldn&rsquo;t summarise this job right now")

    def test_needs_a_post(self):
        self.assertEqual(self.client.get(reverse("jobs:glance", args=[self.job.pk])).status_code, 405)

    def test_unknown_job(self):
        self.assertEqual(self.client.post(reverse("jobs:glance", args=[99999])).status_code, 404)


class SummarizeJobsCommandTests(GlanceTestCase):
    @override_settings(OPENROUTER_API_KEY=FAKE_KEY)
    @patch(CALL_AI, return_value=GOOD_REPLY)
    def test_summarises_jobs_without_one_up_to_the_limit(self, fake_ai):
        second = Job.objects.create(company=self.company, title="Strategy Lead", location="NYC", posted_date=date(2026, 11, 29),
                                    apply_url="https://jobs.ashbyhq.com/ramp/2", source=Job.Source.ASHBY, description="<p>Plan things</p>")
        out = StringIO()
        call_command("summarize_jobs", "--limit", "1", stdout=out)
        self.assertIn("1 summaries made", out.getvalue())
        call_command("summarize_jobs", stdout=StringIO())
        second.refresh_from_db()
        self.assertIsNotNone(second.glance)
        self.assertEqual(fake_ai.call_count, 2)

    def test_without_key_does_nothing(self):
        out = StringIO()
        with patch(CALL_AI) as fake_ai:
            call_command("summarize_jobs", stdout=out)
            fake_ai.assert_not_called()
        self.assertIn("OPENROUTER_API_KEY is not set", out.getvalue())


class ImportSavesDetailsTests(TestCase):
    def test_import_saves_the_new_details(self):
        company = Company.objects.create(name="Acme", careers_url="https://jobs.ashbyhq.com/acme")
        feed = {"jobs": [{"title": "Product Manager", "jobUrl": "https://jobs.ashbyhq.com/acme/1", "location": "NYC",
                          "descriptionHtml": "<p>Own the roadmap</p>", "employmentType": "FullTime",
                          "workplaceType": "Remote", "compensation": {"compensationTierSummary": "$150K"}}]}
        with patch("jobs.management.commands.import_jobs.fetch_jobs",
                   return_value=parse_feed(Job.Source.ASHBY, feed)):
            call_command("import_jobs", stdout=StringIO())
        job = Job.objects.get(company=company)
        self.assertEqual((job.description, job.employment_type, job.workplace_type, job.compensation),
                         ("<p>Own the roadmap</p>", "Full time", "Remote", "$150K"))
