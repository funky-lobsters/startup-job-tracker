"""Tests for the AI reading startups' own careers pages (issue #108, part 2).

No network, no browser, no real AI: page downloads go to a fake web, Playwright is reported as not installed, and the
AI's answers are fixed JSON. Companies and pages are made up.
"""

import json
import types
from datetime import date
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings

from recommendations.ai import AIError

from . import page_reader, scout
from .models import Company, Job, ScoutLead
from .test_scout import FakeWeb, ashby_feed

TODAY = date(2026, 12, 7)
REAL_RENDER = page_reader.render_in_browser  # the real one (most tests replace it with "no browser")

CAREERS_HTML = b"""<html><head><title>Careers</title><script>var secret = "Head of Rocket Science";</script></head>
<body><h1>Join Nova</h1><p>We're a seed-stage health startup in New York.</p>
<ul>
  <li><a href="/careers/chief-of-staff">Chief of Staff</a> &middot; New York, NY &middot; Full-time</li>
  <li><a href="/careers/ops-lead#apply">Operations Lead</a> &middot; Remote</li>
  <li>Founding Engineer &middot; New York, NY</li>
</ul>
<a href="https://nova.example.org/blog">Blog</a></body></html>"""


def ai_jobs(*jobs):
    return json.dumps({"jobs": [dict({"title": "", "location": "", "link": "", "employment_type": ""}, **job) for job in jobs]})


class TextAndLinksTests(SimpleTestCase):
    def test_visible_text_and_absolute_links(self):
        text, links = page_reader.text_and_links(CAREERS_HTML.decode(), "https://nova.example.org/careers")
        self.assertIn("Chief of Staff · New York, NY · Full-time", text)
        self.assertNotIn("Rocket Science", text)  # script contents are not page text
        self.assertIn(("https://nova.example.org/careers/chief-of-staff", "Chief of Staff"), links)
        self.assertIn(("https://nova.example.org/careers/ops-lead", "Operations Lead"), links)  # #fragment dropped

    def test_fingerprint_changes_with_the_page(self):
        a = page_reader.fingerprint("Chief of Staff", [])
        self.assertEqual(a, page_reader.fingerprint("Chief of Staff", []))
        self.assertNotEqual(a, page_reader.fingerprint("Chief of Staff\nOps Lead", []))


class CheckJobsTests(SimpleTestCase):
    def check(self, reply):
        text, links = page_reader.text_and_links(CAREERS_HTML.decode(), "https://nova.example.org/careers")
        return page_reader.check_jobs(reply, "https://nova.example.org/careers", text, links, TODAY)

    def test_keeps_only_jobs_really_on_the_page(self):
        postings = self.check(ai_jobs(
            {"title": "Chief of Staff", "location": "New York, NY", "link": "https://nova.example.org/careers/chief-of-staff",
             "employment_type": "Full-time"},
            {"title": "operations lead", "location": "Remote"},                       # case differs: still on the page
            {"title": "VP of Partnerships", "location": "New York, NY"},              # invented: not on the page
            {"title": "Head of Rocket Science"},                                       # only inside a <script>
            {"title": "Chief of Staff", "location": "New York, NY"},                  # duplicate
        ))
        self.assertEqual([p.title for p in postings], ["Chief of Staff", "operations lead"])
        first, second = postings
        self.assertEqual(first.apply_url, "https://nova.example.org/careers/chief-of-staff")
        self.assertEqual((first.location, first.employment_type, first.posted_date), ("New York, NY", "Full time", TODAY))
        self.assertEqual(second.apply_url, "https://nova.example.org/careers#" + page_reader.slug("operations lead", "Remote"))
        self.assertEqual(second.workplace_type, "Remote")

    def test_made_up_links_and_locations_are_not_used(self):
        [posting] = self.check(ai_jobs({"title": "Chief of Staff", "location": "Paris, France",
                                        "link": "https://evil.example.org/phish"}))
        self.assertTrue(posting.apply_url.startswith("https://nova.example.org/careers#chief-of-staff-"))
        self.assertEqual(posting.location, "Not listed")

    def test_bad_answer_is_an_error(self):
        with self.assertRaises(page_reader.PageReadError):
            self.check("not json")
        with self.assertRaises(page_reader.PageReadError):
            self.check(json.dumps({"jobs": "Chief of Staff"}))


class PageReaderTestCase(TestCase):
    def setUp(self):
        scout.reset_caches()
        for target, value in [("jobs.page_reader.render_in_browser", lambda url: None)]:
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def web(self, pages):
        fake = FakeWeb(pages)
        for target in ("jobs.job_boards.download", "jobs.scout.download", "jobs.page_reader.download"):
            patcher = patch(target, fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        return fake

    def ai(self, *replies):
        answers = [json.dumps(r) if isinstance(r, dict) else r for r in replies]

        def fake(messages, **kwargs):
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        mocks = []
        for target in ("jobs.page_reader.call_openrouter", "jobs.scout_ai.call_openrouter"):
            patcher = patch(target, side_effect=fake)
            mocks.append(patcher.start())
            self.addCleanup(patcher.stop)
        return mocks


@override_settings(OPENROUTER_API_KEY="test-key", SCOUT_READS_CAREERS_PAGES=True)
class ScoutReadsCareersPageTests(PageReaderTestCase):
    PROFILE = {"stage": "seed", "industry": "health", "location": "New York, NY", "description": "Care navigation.",
               "careers_url": "", "is_vc_fund": False}

    def nova_lead(self):
        return ScoutLead.objects.create(domain="nova.example.org", name="Nova", website="https://nova.example.org",
                                        found_via=Company.Discovery.WEB_SEARCH, facts={"news": "Seed round"})

    def test_startup_without_a_job_board_is_added_from_its_careers_page(self):
        self.nova_lead()
        self.web({"https://nova.example.org": b'<a href="/careers">We are hiring</a>',
                  "https://nova.example.org/careers": CAREERS_HTML})
        page_ai, lookup_ai = self.ai(self.PROFILE, ai_jobs({"title": "Chief of Staff", "location": "New York, NY"},
                                                           {"title": "Founding Engineer"}))
        summary = scout.run(sources=set(), limit=10, min_year=2024, topics=[], use_ai=True, log=lambda line: None)
        self.assertEqual(summary["added"], 1)
        company = Company.objects.get()
        self.assertEqual(company.careers_url, "https://nova.example.org/careers")
        self.assertEqual(len(company.careers_page_fingerprint), 64)
        self.assertEqual(list(company.jobs.values_list("title", "source")), [("Chief of Staff", "website")])  # engineer skipped
        self.assertIn("Careers page (read by AI)", ScoutLead.objects.get().reason)

    def test_switch_off(self):
        self.nova_lead()
        self.web({"https://nova.example.org": b'<a href="/careers">Careers</a>', "https://nova.example.org/careers": CAREERS_HTML})
        self.ai(self.PROFILE)
        scout.run(sources=set(), limit=10, min_year=2024, topics=[], use_ai=True, read_pages=False, log=lambda line: None)
        self.assertFalse(Company.objects.exists())
        with override_settings(SCOUT_READS_CAREERS_PAGES=False):
            self.assertFalse(page_reader.enabled())

    def test_page_that_embeds_a_job_board_uses_the_board(self):
        self.nova_lead()
        # The plain download shows nothing, but in a real browser the page shows an Ashby widget.
        self.web({"https://nova.example.org": b'<a href="/careers">Careers</a>', "https://nova.example.org/careers": b"<div id=app></div>",
                  "https://api.ashbyhq.com/posting-api/job-board/nova?includeCompensation=true": ashby_feed("Chief of Staff")})
        self.ai(self.PROFILE)
        with patch("jobs.page_reader.render_in_browser",
                   return_value='<iframe src="https://jobs.ashbyhq.com/nova/embed"></iframe>'):
            scout.run(sources=set(), limit=10, min_year=2024, topics=[], use_ai=True, log=lambda line: None)
        self.assertEqual(Company.objects.get().careers_url, "https://jobs.ashbyhq.com/nova")

    def test_robots_txt_blocks_the_careers_page(self):
        self.nova_lead()
        self.web({"https://nova.example.org/robots.txt": b"User-agent: *\nDisallow: /careers",
                  "https://nova.example.org": b'<a href="/careers">Careers</a>', "https://nova.example.org/careers": CAREERS_HTML})
        page_ai, lookup_ai = self.ai(self.PROFILE)
        scout.run(sources=set(), limit=10, min_year=2024, topics=[], use_ai=True, log=lambda line: None)
        self.assertFalse(Company.objects.exists())
        self.assertIn("robots.txt", ScoutLead.objects.get().reason)
        self.assertEqual((lookup_ai.call_count, page_ai.call_count), (1, 0))  # the page was never sent to the AI


@override_settings(OPENROUTER_API_KEY="test-key", SCOUT_READS_CAREERS_PAGES=True)
class ImportCareersPageTests(PageReaderTestCase):
    def setUp(self):
        super().setUp()
        self.company = Company.objects.create(name="Nova", careers_url="https://nova.example.org/careers")

    def run_import(self, *args):
        out = StringIO()
        call_command("import_jobs", *args, stdout=out)
        return out.getvalue()

    def test_reads_the_page_and_only_calls_the_ai_again_when_it_changes(self):
        fake = self.web({"https://nova.example.org/careers": CAREERS_HTML})
        page_ai, _ = self.ai(ai_jobs({"title": "Chief of Staff", "link": "https://nova.example.org/careers/chief-of-staff"}))
        self.assertIn("Nova (careers page, read by AI): 1 new", self.run_import())
        job = Job.objects.get()
        self.assertEqual((job.title, job.source, job.apply_url),
                         ("Chief of Staff", "website", "https://nova.example.org/careers/chief-of-staff"))
        first_seen = job.posted_date

        self.assertIn("unchanged since last time, 1 jobs kept (no AI call)", self.run_import())
        self.assertEqual(page_ai.call_count, 1)

        fake.pages["https://nova.example.org/careers"] = CAREERS_HTML.replace(b"Chief of Staff</a>", b"Chief of Staff</a> (filled)")
        self.ai(ai_jobs({"title": "Operations Lead"}))
        out = self.run_import()
        self.assertIn("1 new", out)
        self.assertIn("1 closed", out)
        self.assertEqual(list(Job.objects.filter(is_open=True).values_list("title", flat=True)), ["Operations Lead"])
        self.assertEqual(Job.objects.get(title="Chief of Staff").posted_date, first_seen)

    def test_page_jobs_are_left_alone_when_reading_is_off_or_at_start_up(self):
        Job.objects.create(company=self.company, title="Chief of Staff", location="NYC", posted_date=TODAY,
                           apply_url="https://nova.example.org/careers#chief-of-staff", source=Job.Source.WEBSITE)
        fake = self.web({})
        self.assertIn("not this run (the app is starting up)", self.run_import("--max-seconds", "30"))
        self.assertIn("not this run (page reading is switched off)", self.run_import("--no-page-reading"))
        with override_settings(OPENROUTER_API_KEY=""):
            self.assertIn("not this run (page reading is switched off)", self.run_import())
        self.assertTrue(Job.objects.get().is_open)
        self.assertEqual(fake.visited, [])

    def test_unreadable_page_leaves_jobs_unchanged(self):
        Job.objects.create(company=self.company, title="Chief of Staff", location="NYC", posted_date=TODAY,
                           apply_url="https://nova.example.org/careers#chief-of-staff", source=Job.Source.WEBSITE)
        self.web({})
        self.assertIn("Its jobs were left unchanged", self.run_import())
        self.assertTrue(Job.objects.get().is_open)

    def test_ai_failure_leaves_jobs_unchanged(self):
        self.web({"https://nova.example.org/careers": CAREERS_HTML})
        self.ai(AIError("down"))
        self.assertIn("the AI couldn't read the page", self.run_import())
        self.assertEqual(Company.objects.get().careers_page_fingerprint, "")

    def test_page_that_moved_to_a_job_board_switches_to_it(self):
        self.web({"https://nova.example.org/careers": b'<a href="https://jobs.lever.co/nova">Open roles</a>',
                  "https://api.lever.co/v0/postings/nova?mode=json": json.dumps([
                      {"text": "Chief of Staff", "hostedUrl": "https://jobs.lever.co/nova/1", "categories": {"location": "NYC"},
                       "createdAt": 1764000000000}]).encode()})
        self.assertIn("its careers page uses Lever, switched to it", self.run_import())
        self.assertEqual(Company.objects.get().careers_url, "https://jobs.lever.co/nova")
        self.assertEqual(Job.objects.get().source, "lever")


class JobPageLabelTests(TestCase):
    def test_ai_read_jobs_are_labelled(self):
        company = Company.objects.create(name="Nova")
        job = Job.objects.create(company=company, title="Chief of Staff", location="NYC", posted_date=TODAY,
                                 apply_url="https://nova.example.org/careers#chief-of-staff", source=Job.Source.WEBSITE)
        page = self.client.get(f"/jobs/{job.pk}/").content.decode()
        self.assertIn("Our AI read this job from Nova&rsquo;s own careers page", page)
        self.assertIn("First seen", page)
        Job.objects.filter(pk=job.pk).update(source=Job.Source.ASHBY)
        page = self.client.get(f"/jobs/{job.pk}/").content.decode()
        self.assertNotIn("Our AI read this job", page)


@override_settings(OPENROUTER_API_KEY="test-key", SCOUT_READS_CAREERS_PAGES=True)
class PageReaderSafetyTests(PageReaderTestCase):
    PROFILE = ScoutReadsCareersPageTests.PROFILE

    def test_careers_page_of_a_company_we_list_is_not_used_again(self):
        Company.objects.create(name="Nova Labs", website="https://novalabs.example.org",
                               careers_url="https://nova.example.org/careers")
        ScoutLead.objects.create(domain="nova.example.org", name="Nova", website="https://nova.example.org",
                                 found_via=Company.Discovery.WEB_SEARCH)
        self.web({"https://nova.example.org": b'<a href="/careers">Careers</a>', "https://nova.example.org/careers": CAREERS_HTML})
        page_ai, _ = self.ai(self.PROFILE)
        scout.run(sources=set(), limit=10, min_year=2024, topics=[], use_ai=True, log=lambda line: None)
        self.assertEqual(Company.objects.count(), 1)
        self.assertIn("already belongs to Nova Labs", ScoutLead.objects.get().reason)
        page_ai.assert_not_called()

    def test_ai_suggested_page_must_be_on_the_startups_site_or_a_known_host(self):
        self.web({})
        self.assertEqual(scout.careers_pages("https://nova.example.org", "https://jobs.nova.example.org/open"),
                         ["https://jobs.nova.example.org/open"])
        self.assertEqual(scout.careers_pages("https://nova.example.org", "https://nova.notion.site/Jobs-123"),
                         ["https://nova.notion.site/Jobs-123"])
        for elsewhere in ["https://evilnotion.site/jobs", "https://notnova.example.org/jobs", "https://other.example.com/jobs"]:
            self.assertEqual(scout.careers_pages("https://nova.example.org", elsewhere), [], elsewhere)

    def test_browser_refuses_private_addresses(self):
        """The real render_in_browser with a fake Playwright: requests to private addresses are blocked."""
        decisions = {}

        class FakeRoute:
            def __init__(self, url):
                self.request = type("Request", (), {"url": url})()

            def continue_(self):
                decisions[self.request.url] = "loaded"

            def abort(self):
                decisions[self.request.url] = "blocked"

        class FakeContext:
            def route(self, pattern, handler):
                self.handler = handler

            def new_page(self):
                return FakePage(self)

        class FakePage:
            url = "about:blank"

            def __init__(self, context):
                self.context = context

            def goto(self, url, **options):
                self.url = url
                for request in [url, "http://intranet.example.org/admin", "https://cdn.example.org/app.js", "file:///etc/x"]:
                    self.context.handler(FakeRoute(request))
                raise RuntimeError("Timeout 25000ms exceeded")  # slow page: what it showed so far is still used

            def wait_for_load_state(self, state, **options):
                raise RuntimeError("Timeout 6000ms exceeded")

            def content(self):
                return "<html>Careers</html>"

        contexts = []

        class FakeBrowser:
            def new_context(self, **options):
                contexts.append(options)
                return FakeContext()

            def close(self):
                pass

        class FakePlaywright:
            def __enter__(self):
                browser = FakeBrowser()
                return type("PW", (), {"chromium": type("C", (), {"launch": lambda self: browser})()})()

            def __exit__(self, *args):
                return False

        sync_api = types.ModuleType("playwright.sync_api")
        sync_api.Error = RuntimeError
        sync_api.sync_playwright = FakePlaywright
        ips = {"nova.example.org": "93.184.215.14", "cdn.example.org": "93.184.215.15", "intranet.example.org": "10.0.0.5"}

        def resolve(host, port):
            return [(2, 1, 6, "", (ips[host], 0))]

        with patch.dict("sys.modules", {"playwright": types.ModuleType("playwright"), "playwright.sync_api": sync_api}), \
                patch("jobs.job_boards.socket.getaddrinfo", side_effect=resolve):
            self.assertEqual(REAL_RENDER("https://nova.example.org/careers"), "<html>Careers</html>")
            self.assertEqual(decisions, {"https://nova.example.org/careers": "loaded",
                                         "http://intranet.example.org/admin": "blocked",
                                         "https://cdn.example.org/app.js": "loaded", "file:///etc/x": "blocked"})
            self.assertEqual(contexts[0]["service_workers"], "block")
            with self.assertRaises(page_reader.PageReadError):
                REAL_RENDER("https://intranet.example.org/careers")

    def test_without_playwright_the_page_is_downloaded(self):
        with patch.dict("sys.modules", {"playwright": None, "playwright.sync_api": None}):
            self.assertIsNone(REAL_RENDER("https://nova.example.org/careers"))



class StricterChecksTests(SimpleTestCase):
    NAV = """<nav><a href="/sales">Sales</a><a href="/ops">Operations</a><a href="/partners">Partners</a></nav>
    <h2>Open roles</h2>
    <p><a href="/careers/42-chief-of-staff">Chief of Staff</a></p><p>New York, NY</p>
    <p>Founding Account Executive</p><p>Remote</p>
    <p><a href="/careers/43-ops">Ops</a> Austin, TX</p>"""

    def check(self, *jobs):
        text, links = page_reader.text_and_links(self.NAV, "https://nova.example.org/careers")
        return page_reader.check_jobs(ai_jobs(*jobs), "https://nova.example.org/careers", text, links, TODAY)

    def test_titles_glued_from_two_menu_items_are_dropped(self):
        self.assertEqual(self.check({"title": "Sales Operations"}), [])

    def test_one_word_titles_need_their_own_job_link(self):
        self.assertEqual(self.check({"title": "Partners", "link": "https://nova.example.org/partners"}), [])
        self.assertEqual(self.check({"title": "Operations"}), [])
        [ops] = self.check({"title": "Ops", "link": "https://nova.example.org/careers/43-ops", "location": "Austin, TX"})
        self.assertEqual((ops.apply_url, ops.location), ("https://nova.example.org/careers/43-ops", "Austin, TX"))

    def test_location_must_be_next_to_the_title(self):
        jobs = self.check({"title": "Chief of Staff", "location": "Remote"},             # Remote belongs to the next job
                          {"title": "Founding Account Executive", "location": "Remote"})
        self.assertEqual([(j.title, j.location) for j in jobs],
                         [("Chief of Staff", "Not listed"), ("Founding Account Executive", "Remote")])

    def test_same_title_in_two_cities_and_long_titles_get_different_links(self):
        self.assertNotEqual(page_reader.slug("Chief of Staff", "NYC"), page_reader.slug("Chief of Staff", "Austin"))
        long_a, long_b = "A" * 90 + " one", "A" * 90 + " two"
        self.assertNotEqual(page_reader.slug(long_a), page_reader.slug(long_b))


class CareersPageHostTests(TestCase):
    def setUp(self):
        scout.reset_caches()
        patcher = patch("jobs.scout.download", FakeWeb({}))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_shared_careers_sites_need_the_startups_name(self):
        ok = ["https://wellfound.com/company/nova/jobs", "https://nova.notion.site/Jobs-1", "https://nova-health.notion.site/x",
              "https://apply.workable.com/novahealth/"]
        bad = ["https://wellfound.com/company/someone-else/jobs", "https://www.gem.com/careers", "https://www.rippling.com/careers",
               "https://other-startup.notion.site/Jobs-1", "https://jobs.gem.com/acme"]
        for url in ok:
            self.assertEqual(scout.careers_pages("https://nova.example.org", url, "Nova Health"), [url], url)
        for url in bad:
            self.assertEqual(scout.careers_pages("https://nova.example.org", url, "Nova Health"), [], url)

    def test_page_owner_ignores_scheme_www_and_trailing_slash(self):
        company = Company.objects.create(name="Nova", careers_url="https://www.nova.example.org/careers/")
        self.assertEqual(scout.page_owner("http://nova.example.org/careers"), company)
        self.assertIsNone(scout.page_owner("https://nova.example.org/jobs"))


@override_settings(OPENROUTER_API_KEY="test-key", SCOUT_READS_CAREERS_PAGES=True)
class CareersPageRobustnessTests(PageReaderTestCase):
    def setUp(self):
        super().setUp()
        self.company = Company.objects.create(name="Nova", careers_url="https://nova.example.org/careers")
        Company.objects.create(name="Zeta", careers_url="https://jobs.ashbyhq.com/zeta")

    def run_import(self, *args):
        out = StringIO()
        call_command("import_jobs", *args, stdout=out)
        return out.getvalue()

    def test_an_odd_page_never_stops_the_other_companies(self):
        self.web({"https://api.ashbyhq.com/posting-api/job-board/zeta?includeCompensation=true": ashby_feed("Chief of Staff")})
        with patch("jobs.page_reader.read_careers_page", side_effect=KeyError("odd feed")):
            out = self.run_import()
        self.assertIn("Nova: unexpected problem with its careers page (KeyError", out)
        self.assertIn("Zeta (Ashby): 1 new", out)

    def test_one_empty_read_keeps_the_jobs_two_in_a_row_close_them(self):
        Job.objects.create(company=self.company, title="Chief of Staff", location="NYC", posted_date=TODAY,
                           apply_url="https://nova.example.org/careers/chief-of-staff", source=Job.Source.WEBSITE)
        self.web({"https://nova.example.org/careers": b"<h1>Careers</h1><p>Loading our open roles, one moment please...</p>",
                  "https://api.ashbyhq.com/posting-api/job-board/zeta?includeCompensation=true": ashby_feed()})
        self.ai(ai_jobs(), ai_jobs())
        self.assertIn("found no jobs on its careers page this time", self.run_import())
        self.assertTrue(Job.objects.get(company=self.company).is_open)
        self.assertEqual(Company.objects.get(name="Nova").careers_page_fingerprint, "")  # read again next time
        self.run_import()
        self.assertFalse(Job.objects.get(company=self.company).is_open)
        self.assertEqual(Company.objects.get(name="Nova").careers_page_empty_reads, 0)

    def test_a_job_whose_link_changed_is_kept_not_recreated(self):
        Job.objects.create(company=self.company, title="Chief of Staff", location="Not listed", posted_date=date(2026, 11, 1),
                           apply_url="https://nova.example.org/careers/chief-of-staff", source=Job.Source.WEBSITE)
        self.web({"https://nova.example.org/careers": CAREERS_HTML,
                  "https://api.ashbyhq.com/posting-api/job-board/zeta?includeCompensation=true": ashby_feed()})
        self.ai(ai_jobs({"title": "Chief of Staff"}))  # this time without its link
        out = self.run_import()
        self.assertIn("0 new", out)
        job = Job.objects.get(company=self.company)
        self.assertTrue(job.is_open)
        self.assertEqual(job.posted_date, date(2026, 11, 1))
        self.assertTrue(job.apply_url.startswith("https://nova.example.org/careers#chief-of-staff-"))

    def test_page_linking_to_another_companys_board_is_read_by_the_ai(self):
        page = CAREERS_HTML.replace(b"</body>", b'<a href="https://jobs.ashbyhq.com/zeta">Our friends at Zeta are hiring</a></body>')
        self.web({"https://nova.example.org/careers": page,
                  "https://api.ashbyhq.com/posting-api/job-board/zeta?includeCompensation=true": ashby_feed()})
        page_ai, _ = self.ai(ai_jobs({"title": "Chief of Staff"}))
        self.run_import()
        self.assertEqual(Company.objects.get(name="Nova").careers_url, "https://nova.example.org/careers")  # not switched
        self.assertEqual(list(Job.objects.filter(company=self.company).values_list("title", flat=True)), ["Chief of Staff"])
        self.assertEqual(page_ai.call_count, 1)



def fake_browser(goto):
    """A fake Playwright whose page.goto is `goto(page, url)` (returns a response or raises)."""
    class Page:
        url = "about:blank"

        def goto(self, url, **options):
            return goto(self, url)

        def wait_for_load_state(self, *args, **options):
            pass

        def content(self):
            return "<html>Careers</html>"

    class Context:
        def route(self, pattern, handler):
            pass

        def new_page(self):
            return Page()

    class Browser:
        def new_context(self, **options):
            return Context()

        def close(self):
            pass

    class Playwright:
        def __enter__(self):
            browser = Browser()
            return type("PW", (), {"chromium": type("C", (), {"launch": lambda self: browser})()})()

        def __exit__(self, *args):
            return False

    sync_api = types.ModuleType("playwright.sync_api")
    sync_api.Error = RuntimeError
    sync_api.sync_playwright = Playwright
    return patch.dict("sys.modules", {"playwright": types.ModuleType("playwright"), "playwright.sync_api": sync_api})


class BrowserFallbackTests(SimpleTestCase):
    def public(self):
        return patch("jobs.job_boards.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.215.14", 0))])

    def test_page_that_never_opened_falls_back_to_the_plain_download(self):
        def goto(page, url):
            raise RuntimeError("net::ERR_NAME_NOT_RESOLVED")  # page.url stays about:blank
        with fake_browser(goto), self.public():
            self.assertIsNone(REAL_RENDER("https://nova.example.org/careers"))

    def test_error_or_bot_check_page_is_not_read_as_no_jobs(self):
        def goto(page, url):
            page.url = url
            return type("Response", (), {"status": 403})()
        with fake_browser(goto), self.public(), self.assertRaises(page_reader.PageReadError) as caught:
            REAL_RENDER("https://nova.example.org/careers")
        self.assertIn("HTTP 403", str(caught.exception))


class JobLinkTests(SimpleTestCase):
    def test_one_word_titles_need_a_posting_like_link(self):
        for path in ["/careers/42-ops", "/jobs/3f2a9c1e-1b2c-4d5e-8f90-123456789abc", "/positions/7", "/openings/ops-2026"]:
            self.assertTrue(page_reader.JOB_LINK.search(path), path)
        for path in ["/careers/operations", "/careers/sales", "/team/partners", "/jobs/ops", "/about"]:
            self.assertFalse(page_reader.JOB_LINK.search(path), path)


class NamesStartupTests(SimpleTestCase):
    def test_generic_words_and_the_careers_sites_own_name_dont_count(self):
        # app.nova.com's first part is "app": that must not match every app.dover.com page.
        self.assertFalse(scout.names_startup("https://app.dover.com/jobs/acme", "https://app.nova.com", "Nova"))
        self.assertTrue(scout.names_startup("https://app.dover.com/jobs/nova", "https://app.nova.com", "Nova"))
        self.assertFalse(scout.names_startup("https://notion.notion.site/Jobs", "https://jobs.example.org", "Jobs"))
        self.assertTrue(scout.names_startup("https://nova.notion.site/Open-roles", "https://nova.example.org", "Nova"))


@override_settings(OPENROUTER_API_KEY="test-key", SCOUT_READS_CAREERS_PAGES=True)
class DayToDayTests(PageReaderTestCase):
    """How a careers page's jobs are kept from one day to the next."""

    def setUp(self):
        super().setUp()
        self.company = Company.objects.create(name="Nova", careers_url="https://nova.example.org/careers")

    def run_import(self):
        out = StringIO()
        call_command("import_jobs", stdout=out)
        return out.getvalue()

    def test_empty_reads_only_close_jobs_when_they_come_in_a_row(self):
        fake = self.web({"https://nova.example.org/careers": CAREERS_HTML})
        glitch = b"<h1>Careers</h1><p>Loading our open roles, one moment please...</p>"
        self.ai(ai_jobs({"title": "Chief of Staff"}))
        self.run_import()                                                     # day 1: one job
        fake.pages["https://nova.example.org/careers"] = glitch
        self.ai(ai_jobs())
        self.run_import()                                                     # day 2: glitch, job kept
        fake.pages["https://nova.example.org/careers"] = CAREERS_HTML
        self.assertIn("unchanged since last time", self.run_import())         # day 3: page back as before
        fake.pages["https://nova.example.org/careers"] = glitch
        self.ai(ai_jobs())
        self.run_import()                                                     # weeks later: one glitch
        self.assertTrue(Job.objects.get().is_open)                            # not closed: not two in a row

    def same_title_page(self, first, second):
        rows = {"nyc": b'<li><a href="/careers/1">Account Executive</a> New York, NY</li>',
                "austin": b'<li><a href="/careers/2">Account Executive</a> Austin, TX</li>'}
        return b"<h1>Careers at Nova</h1><ul>" + rows[first] + rows[second] + b"</ul>"

    def test_same_title_in_two_cities_both_orders(self):
        nyc = {"title": "Account Executive", "location": "New York, NY", "link": "https://nova.example.org/careers/1"}
        austin = {"title": "Account Executive", "location": "Austin, TX", "link": "https://nova.example.org/careers/2"}
        for first, second, answer in [("austin", "nyc", (austin, nyc)), ("nyc", "austin", (nyc, austin))]:
            Job.objects.all().delete()
            Company.objects.filter(pk=self.company.pk).update(careers_page_fingerprint="")
            saved = Job.objects.create(company=self.company, title="Account Executive", location="New York, NY",
                                       posted_date=date(2026, 11, 1), source=Job.Source.WEBSITE,
                                       apply_url="https://nova.example.org/careers/1")
            self.web({"https://nova.example.org/careers": self.same_title_page(first, second)})
            self.ai(ai_jobs(*answer))
            self.assertIn("1 new", self.run_import())
            jobs = {job.apply_url: job for job in Job.objects.filter(is_open=True)}
            self.assertEqual(set(jobs), {"https://nova.example.org/careers/1", "https://nova.example.org/careers/2"})
            self.assertEqual(jobs["https://nova.example.org/careers/1"].pk, saved.pk)  # the saved NYC job is still NYC
            self.assertEqual(jobs["https://nova.example.org/careers/1"].location, "New York, NY")
