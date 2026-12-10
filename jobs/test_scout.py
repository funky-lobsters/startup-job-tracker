"""Tests for the startup scout (issue #108) and YC's job board.

No test uses the network or the real AI: `download` is replaced by a fake web (a dict of address -> page) and
`call_openrouter` by a fake that returns fixed JSON. Companies, websites and jobs below are made up.
"""

import html
import json
from datetime import date, timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from recommendations.ai import AIError

from . import scout, scout_ai
from .job_boards import (JobBoardError, careers_url_for, fetch_yc_jobs, markdown_to_html, parse_careers_url,
                         parse_yc_jobs_page)
from .models import Company, Job, ScoutLead

YC = "https://www.ycombinator.com"
TODAY = date(2026, 12, 7)


def yc_page(props):
    """A ycombinator.com page as YC sends it: the data is JSON inside data-page="...", HTML-escaped."""
    data = html.escape(json.dumps({"component": "Page", "props": props}), quote=True)
    return f'<html><body><div id="app" data-page="{data}"></div></body></html>'.encode()


def yc_job(slug, job_id, title, role="operations", created="18 days", **extra):
    return {"id": job_id, "title": title, "url": f"/companies/{slug}/jobs/{job_id}-x", "location": "New York, NY, US",
            "type": "Full-time", "role": role, "prettyRole": role.title(), "salaryRange": "$90K - $120K",
            "equityRange": "0.5% - 1.0%", "createdAt": created, **extra}


def yc_jobs_page(slug, *jobs):
    return yc_page({"company": {"slug": slug}, "jobPostings": list(jobs)})


def yc_job_page(description):
    return yc_page({"job": {"description": description}})


def directory_entry(name, slug, batch="Fall 2026", website=None, **extra):
    return {"name": name, "slug": slug, "website": website or f"https://{slug}.example.org", "batch": batch,
            "status": "Active", "isHiring": True, "industry": "Fintech", "stage": "Early",
            "one_liner": f"{name} does things", "all_locations": "New York, NY, USA", "team_size": 4, **extra}


def ashby_feed(*titles):
    return json.dumps({"jobs": [{"title": t, "location": "Remote", "jobUrl": f"https://jobs.ashbyhq.com/acme/{i}",
                                 "publishedAt": "2026-12-01T10:00:00Z", "isListed": True} for i, t in enumerate(titles)]}).encode()


class FakeWeb:
    """Replaces jobs.job_boards.download (and the copy imported in jobs.scout): known addresses only."""

    def __init__(self, pages):
        self.pages = pages
        self.visited = []

    def __call__(self, url, accept="application/json", timeout=None, max_bytes=None, **options):
        self.visited.append(url)
        if url in self.pages:
            return self.pages[url]
        raise JobBoardError(f"could not download {url} (HTTPError: 404)")


class ScoutTestCase(TestCase):
    def setUp(self):
        scout.reset_caches()

    def web(self, pages):
        fake = FakeWeb(pages)
        for target in ("jobs.job_boards.download", "jobs.scout.download"):
            patcher = patch(target, fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        return fake

    def ai(self, *replies):
        """Fake AI answers, in order (dicts become JSON; exceptions are raised)."""
        answers = [json.dumps(r) if isinstance(r, dict) else r for r in replies]

        def fake(messages, **kwargs):
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        patcher = patch("jobs.scout_ai.call_openrouter", side_effect=fake)
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def lead(self, name="Acme", domain="acme.example.org", via=Company.Discovery.YC, **facts):
        return ScoutLead.objects.create(domain=domain, name=name, website=f"https://{domain}", found_via=via, facts=facts)

    def run_scout(self, **kwargs):
        options = {"sources": set(), "limit": 50, "min_year": 2024, "topics": [], "use_ai": False, "log": lambda line: None}
        options.update(kwargs)
        return scout.run(**options)


# --- YC's job board ------------------------------------------------------------------------------------------

class YCJobBoardTests(SimpleTestCase):
    def test_yc_careers_urls(self):
        for url in [f"{YC}/companies/acme/jobs", f"{YC}/companies/acme", "https://ycombinator.com/companies/acme/jobs/"]:
            self.assertEqual(parse_careers_url(url), (Job.Source.YC, "acme"), url)
        for url in [f"{YC}/companies", f"{YC}/jobs/acme", f"{YC}/library/acme"]:
            self.assertIsNone(parse_careers_url(url), url)
        for provider, board in [(Job.Source.YC, "acme"), (Job.Source.ASHBY, "acme"), (Job.Source.GREENHOUSE, "acme"),
                                (Job.Source.LEVER, "acme")]:
            self.assertEqual(parse_careers_url(careers_url_for(provider, board)), (provider, board))

    def test_reads_postings_from_the_page_data(self):
        page = yc_jobs_page("acme", yc_job("acme", 1, "Founder's Associate"),
                            yc_job("acme", 2, "Founding Member of Technical Staff", role="eng", created="about 1 month"),
                            yc_job("acme", 3, "", role="sales"))  # no title: skipped
        postings = parse_yc_jobs_page(page, today=TODAY)
        self.assertEqual([p.title for p in postings], ["Founder's Associate", "Founding Member of Technical Staff"])
        first, second = postings
        self.assertEqual(first.apply_url, f"{YC}/companies/acme/jobs/1-x")
        self.assertEqual(first.posted_date, TODAY - timedelta(days=18))
        self.assertEqual(first.compensation, "$90K - $120K · 0.5% - 1.0% equity")
        self.assertEqual(first.employment_type, "Full time")
        self.assertFalse(first.technical)
        self.assertTrue(second.technical)  # YC labels it engineering even though the title doesn't say so
        self.assertEqual(second.posted_date, TODAY - timedelta(days=30))

    def test_page_without_job_data_is_an_error(self):
        with self.assertRaises(JobBoardError):
            parse_yc_jobs_page(b"<html><body>Sign in</body></html>")
        with self.assertRaises(JobBoardError):
            parse_yc_jobs_page(yc_page({"company": {}}))

    def test_descriptions_are_fetched_only_for_business_roles(self):
        pages = {f"{YC}/companies/acme/jobs": yc_jobs_page("acme", yc_job("acme", 1, "Chief of Staff"),
                                                           yc_job("acme", 2, "Backend Engineer", role="eng")),
                 f"{YC}/companies/acme/jobs/1-x": yc_job_page("**About the role**\n\n- Run ops\n- Talk to customers")}
        fake = FakeWeb(pages)
        with patch("jobs.job_boards.download", fake):
            postings = fetch_yc_jobs(f"{YC}/companies/acme/jobs")
        self.assertNotIn(f"{YC}/companies/acme/jobs/2-x", fake.visited)
        self.assertIn("<li>Run ops</li>", postings[0].description)
        self.assertEqual(postings[1].description, "")

    def test_markdown_becomes_safe_html(self):
        out = markdown_to_html("## What you'll do\n\nBuild **things** and *ship*.\n\n- one\n- two\n\n1. first\n\n"
                               "<script>alert(1)</script> [link](https://evil.example)")
        self.assertIn("<h4>What you&#x27;ll do</h4>", out.replace("'", "&#x27;"))
        self.assertIn("<strong>things</strong>", out)
        self.assertIn("<em>ship</em>", out)
        self.assertIn("<ul><li>one</li><li>two</li></ul>", out)
        self.assertIn("<ol><li>first</li></ol>", out)
        self.assertIn("&lt;script&gt;", out)
        self.assertNotIn("evil.example", out)


class ImportYCJobsTests(TestCase):
    def test_technical_yc_roles_are_skipped_and_refresh_time_is_saved(self):
        company = Company.objects.create(name="Acme", careers_url=f"{YC}/companies/acme/jobs")
        pages = {f"{YC}/companies/acme/jobs": yc_jobs_page("acme", yc_job("acme", 1, "Strategy & Operations Lead"),
                                                           yc_job("acme", 2, "Founding Member of Technical Staff", role="eng"))}
        with patch("jobs.job_boards.download", FakeWeb(pages)):
            call_command("import_jobs", stdout=StringIO())
        self.assertEqual(list(Job.objects.values_list("title", "source")), [("Strategy & Operations Lead", "yc")])
        company.refresh_from_db()
        self.assertIsNotNone(company.jobs_refreshed_at)

    def test_time_limit_leaves_the_rest_for_next_time_longest_waiting_first(self):
        old = Company.objects.create(name="Zeta", careers_url="https://jobs.ashbyhq.com/zeta",
                                     jobs_refreshed_at=timezone.now() - timedelta(days=3))
        Company.objects.create(name="Alpha", careers_url="https://jobs.ashbyhq.com/alpha", jobs_refreshed_at=timezone.now())
        fake = FakeWeb({})
        out = StringIO()
        with patch("jobs.job_boards.download", fake):
            call_command("import_jobs", max_seconds=0, stdout=out)
        self.assertIn("Time limit reached: 2 companies left for the next run (Zeta, Alpha)", out.getvalue())
        self.assertEqual(fake.visited, [])
        with patch("jobs.job_boards.download", fake), patch("jobs.management.commands.import_jobs.time.monotonic",
                                                            side_effect=[0, 0, 100, 100]):
            call_command("import_jobs", max_seconds=10, stdout=StringIO())
        self.assertEqual(fake.visited, ["https://api.ashbyhq.com/posting-api/job-board/zeta?includeCompensation=true"])
        self.assertEqual(old.name, "Zeta")


# --- Finding leads -------------------------------------------------------------------------------------------

class YCDirectoryTests(SimpleTestCase):
    def test_keeps_recent_active_hiring_companies_newest_first(self):
        directory = [
            directory_entry("Old Co", "old-co", batch="Winter 2021"),
            directory_entry("Summer Co", "summer-co", batch="Summer 2026"),
            directory_entry("Fall Co", "fall-co", batch="Fall 2026"),
            directory_entry("Dead Co", "dead-co", status="Inactive"),
            directory_entry("Quiet Co", "quiet-co", isHiring=False),
            directory_entry("No Site", "no-site", website="not a website"),
            directory_entry("Bad Slug", "../etc"),
            directory_entry("Spring 25", "spring-25", batch="Spring 2025"),
        ]
        leads = scout.parse_yc_directory(directory, min_year=2025)
        self.assertEqual([lead["name"] for lead in leads], ["Fall Co", "Summer Co", "Spring 25"])
        self.assertEqual(leads[0]["facts"]["yc_slug"], "fall-co")
        self.assertEqual(leads[0]["found_via"], Company.Discovery.YC)
        self.assertEqual(leads[0]["website"], "https://fall-co.example.org")

    def test_bad_directory_is_an_error(self):
        with self.assertRaises(JobBoardError):
            scout.parse_yc_directory({"oops": 1}, 2024)


class WebsiteCleaningTests(SimpleTestCase):
    def test_only_real_public_websites(self):
        self.assertEqual(scout_ai.clean_website("acme.com"), "https://acme.com")
        self.assertEqual(scout_ai.clean_website("https://www.Acme.com/about?x=1"), "https://www.acme.com")
        self.assertEqual(scout_ai.clean_website("https://acme.com/careers", keep_path=True), "https://acme.com/careers")
        for bad in ["", "localhost", "http://127.0.0.1/", "https://10.0.0.5", "ftp://acme.com", "https://intranet.local",
                    "https://user:pw@acme.com", "https://acme.com:8080", "javascript:alert(1)", "nodot"]:
            self.assertEqual(scout_ai.clean_website(bad), "", bad)
        self.assertEqual(scout_ai.domain_of("https://www.Acme.com/x"), "acme.com")


class SaveLeadsTests(TestCase):
    def test_same_domain_is_saved_once(self):
        lead = {"name": "Acme", "website": "https://acme.example.org", "found_via": Company.Discovery.YC}
        self.assertEqual(scout.save_leads([lead, dict(lead, website="https://www.acme.example.org/")]), 1)
        self.assertEqual(scout.save_leads([lead]), 0)
        self.assertEqual(ScoutLead.objects.get().domain, "acme.example.org")


# --- Checking leads ------------------------------------------------------------------------------------------

class CheckLeadTests(ScoutTestCase):
    def yc_lead(self, slug="acme", **facts):
        return self.lead(name=slug.title(), domain=f"{slug}.example.org", yc_slug=slug, batch="Fall 2026",
                         yc_stage="Early", industry="Fintech", one_liner="Payments for clinics", location="Boston, MA, USA",
                         logo_url="https://img.example.org/acme.png", **facts)

    def test_yc_startup_with_a_business_role_is_added_with_its_jobs(self):
        self.yc_lead()
        self.web({f"{YC}/companies/acme/jobs": yc_jobs_page("acme", yc_job("acme", 1, "Founder's Associate"),
                                                            yc_job("acme", 2, "ML Engineer", role="eng"))})
        summary = self.run_scout()
        self.assertEqual((summary["added"], summary["jobs"]), (1, 1))
        company = Company.objects.get()
        self.assertEqual(company.careers_url, f"{YC}/companies/acme/jobs")
        self.assertEqual(company.discovered_via, Company.Discovery.YC)
        self.assertEqual(company.yc_batch, "Fall 2026")
        self.assertEqual(company.stage, Company.Stage.SEED)  # without the AI: recent YC "Early" -> seed
        self.assertEqual(company.industry, Company.Industry.FINTECH)
        self.assertEqual(company.location, "Boston, MA, USA")
        self.assertEqual(company.description, "Payments for clinics")
        self.assertEqual(company.logo_url, "https://img.example.org/acme.png")
        self.assertEqual(list(company.jobs.values_list("title", flat=True)), ["Founder's Associate"])
        lead = ScoutLead.objects.get()
        self.assertEqual((lead.status, lead.company), (ScoutLead.Status.ADDED, company))
        self.assertIn("1 business roles on Y Combinator jobs", lead.reason)

    def test_engineering_only_startup_is_not_added(self):
        self.yc_lead()
        self.web({f"{YC}/companies/acme/jobs": yc_jobs_page("acme", yc_job("acme", 1, "Founding Engineer", role="eng"))})
        summary = self.run_scout()
        self.assertEqual((summary["added"], summary["rejected"]), (0, 1))
        self.assertFalse(Company.objects.exists())
        lead = ScoutLead.objects.get()
        self.assertEqual(lead.status, ScoutLead.Status.REJECTED)
        self.assertIn("has 1 open jobs, none of them business roles", lead.reason)

    def test_job_board_linked_on_the_website_comes_first(self):
        self.yc_lead()
        self.web({
            "https://acme.example.org": b'<a href="/about">About</a><a href="/careers">Careers</a>',
            "https://acme.example.org/careers": b'<iframe src="https://jobs.ashbyhq.com/acme/embed"></iframe>',
            "https://api.ashbyhq.com/posting-api/job-board/acme?includeCompensation=true": ashby_feed("Head of Operations"),
        })
        self.run_scout()
        company = Company.objects.get()
        self.assertEqual(company.careers_url, "https://jobs.ashbyhq.com/acme")
        self.assertEqual(list(company.jobs.values_list("title", "source")), [("Head of Operations", "ashby")])

    def test_robots_txt_is_respected(self):
        self.yc_lead()
        fake = self.web({
            "https://acme.example.org/robots.txt": b"User-agent: *\nDisallow: /",
            "https://acme.example.org": b'<a href="https://jobs.ashbyhq.com/acme">Jobs</a>',
            f"{YC}/companies/acme/jobs": yc_jobs_page("acme", yc_job("acme", 1, "Engineer", role="eng")),
        })
        self.run_scout()
        self.assertNotIn("https://acme.example.org", fake.visited)
        self.assertFalse(Company.objects.exists())

    def test_startup_already_on_the_site_is_not_added_again(self):
        Company.objects.create(name="Acme Inc", website="https://www.acme.example.org")
        self.yc_lead()
        summary = self.run_scout()
        self.assertEqual(summary["already_listed"], 1)
        self.assertEqual(Company.objects.count(), 1)
        self.assertEqual(ScoutLead.objects.get().status, ScoutLead.Status.ALREADY_LISTED)

    def test_running_twice_adds_nothing_twice_and_rejected_leads_wait_before_a_recheck(self):
        self.yc_lead("acme")
        self.yc_lead("beta")
        self.web({f"{YC}/companies/acme/jobs": yc_jobs_page("acme", yc_job("acme", 1, "Chief of Staff")),
                  f"{YC}/companies/beta/jobs": yc_jobs_page("beta", yc_job("beta", 1, "Engineer", role="eng"))})
        self.assertEqual(self.run_scout()["checked"], 2)
        self.assertEqual(self.run_scout()["checked"], 0)  # nothing new, and beta was rejected just now
        ScoutLead.objects.filter(name="Beta").update(checked_at=timezone.now() - timedelta(days=scout.RECHECK_AFTER_DAYS + 1))
        self.assertEqual(self.run_scout()["checked"], 1)
        self.assertEqual(Company.objects.count(), 1)
        self.assertEqual(Job.objects.count(), 1)

    def test_same_name_other_website_is_left_for_the_team(self):
        Company.objects.create(name="Acme", website="https://acme-robots.example.org")
        self.yc_lead()
        self.web({f"{YC}/companies/acme/jobs": yc_jobs_page("acme", yc_job("acme", 1, "Chief of Staff"))})
        lines = []
        summary = self.run_scout(log=lines.append)
        self.assertEqual((summary["check_by_hand"], summary["already_listed"]), (1, 0))
        self.assertEqual(Company.objects.count(), 1)  # maybe the same startup on a second domain: never listed twice
        lead = ScoutLead.objects.get()
        self.assertEqual(lead.status, ScoutLead.Status.CHECK_BY_HAND)
        self.assertIn("same name as Acme (acme-robots.example.org) but another website", lead.reason)
        self.assertTrue(lines[0].startswith("? Acme: same name"))
        self.assertEqual(self.run_scout()["checked"], 0)  # not re-checked every day

    def test_same_name_without_a_website_counts_as_listed(self):
        Company.objects.create(name="ACME")
        self.yc_lead()
        self.assertEqual(self.run_scout()["already_listed"], 1)

    def test_a_job_board_we_already_list_is_never_added_under_another_company(self):
        Company.objects.create(name="Nova Labs", website="https://novalabs.example.org",
                               careers_url="https://job-boards.greenhouse.io/Nova")
        self.lead("Nova Health", "novahealth.example.org", via=Company.Discovery.WEB_SEARCH)
        fake = self.web({"https://novahealth.example.org": b'<a href="https://boards.greenhouse.io/nova">Jobs</a>'})
        self.run_scout()
        self.assertEqual(Company.objects.count(), 1)
        self.assertIn("Greenhouse board 'nova' already belongs to Nova Labs", ScoutLead.objects.get().reason)
        self.assertFalse(any("greenhouse" in url for url in fake.visited))  # not even downloaded

    def test_news_leads_are_checked_before_the_yc_backlog(self):
        for i in range(3):
            self.lead(f"YC {i}", f"yc{i}.example.org", yc_slug=f"yc{i}")
        self.lead("News Co", "news.example.org", via=Company.Discovery.WEB_SEARCH)
        self.assertEqual([lead.name for lead in scout.leads_to_check(2)], ["News Co", "YC 0"])

    def test_yc_growth_companies_are_series_b_plus(self):
        self.assertEqual(scout.yc_stage_guess({"yc_stage": "Growth", "batch": "Winter 2015"}), Company.Stage.SERIES_B_PLUS)
        self.assertEqual(scout.yc_stage_guess({"yc_stage": "Early", "batch": "Winter 2015"}), "")

    def test_look_alike_domains_are_not_the_same_site(self):
        self.assertTrue(scout.same_site("jobs.acme.example.org", "acme.example.org"))
        self.assertFalse(scout.same_site("notacme.example.org", "acme.example.org"))
        self.web({"https://acme.example.org": b'<a href="https://notacme.example.org/careers">Careers</a>'
                                              b'<a href="/jobs">Jobs</a>'})
        self.assertEqual(scout.careers_links("https://acme.example.org"), ["https://acme.example.org/jobs"])

    def test_robots_access_denied_means_do_not_read(self):
        def denied(url, **kwargs):
            raise JobBoardError("forbidden", status=403)
        with patch("jobs.scout.download", side_effect=denied):
            self.assertFalse(scout.allowed_by_robots("https://acme.example.org/careers"))
        scout.reset_caches()
        with patch("jobs.scout.download", side_effect=JobBoardError("server error", status=503)):
            self.assertFalse(scout.allowed_by_robots("https://acme.example.org/careers"))
        scout.reset_caches()
        with patch("jobs.scout.download", side_effect=JobBoardError("not found", status=404)):
            self.assertTrue(scout.allowed_by_robots("https://acme.example.org/careers"))

    def test_one_broken_lead_never_stops_the_run(self):
        self.yc_lead("acme")
        self.yc_lead("beta")
        self.web({f"{YC}/companies/beta/jobs": yc_jobs_page("beta", yc_job("beta", 1, "Chief of Staff"))})
        with patch("jobs.scout.boards_on_website", side_effect=[RuntimeError("boom"), []]):
            summary = self.run_scout()
        self.assertEqual(summary["added"], 1)
        self.assertIn("unexpected problem (RuntimeError: boom)", summary["problems"][0])


@override_settings(OPENROUTER_API_KEY="test-key")
class AILookupTests(ScoutTestCase):
    PROFILE = {"stage": "series_a", "industry": "health", "location": "Austin, TX",
               "description": "Scheduling software for clinics.", "careers_url": "", "is_vc_fund": False}

    def yc_lead(self):
        return self.lead(yc_slug="acme", batch="Fall 2026", yc_stage="Early", industry="Fintech")

    def test_ai_look_up_fills_stage_industry_location_and_description(self):
        self.yc_lead()
        self.web({f"{YC}/companies/acme/jobs": yc_jobs_page("acme", yc_job("acme", 1, "Chief of Staff"))})
        ai = self.ai(self.PROFILE)
        self.run_scout(use_ai=True)
        company = Company.objects.get()
        self.assertEqual((company.stage, company.industry, company.location, company.description),
                         ("series_a", "health", "Austin, TX", "Scheduling software for clinics."))
        self.assertEqual(ai.call_args.kwargs["web_search"], scout_ai.SEARCH_RESULTS)

    def test_ai_is_not_asked_about_startups_we_reject(self):
        self.yc_lead()
        self.web({f"{YC}/companies/acme/jobs": yc_jobs_page("acme", yc_job("acme", 1, "Engineer", role="eng"))})
        ai = self.ai()
        self.run_scout(use_ai=True)
        ai.assert_not_called()

    def test_made_up_values_are_dropped_and_vc_funds_are_marked(self):
        profile = scout_ai.parse_profile(json.dumps(dict(self.PROFILE, stage="series_z", industry="space pirates",
                                                         careers_url="http://localhost/jobs")))
        self.assertEqual((profile["stage"], profile["industry"], profile["careers_url"]), ("", "", ""))
        fund = scout_ai.parse_profile(json.dumps(dict(self.PROFILE, is_vc_fund=True)))
        self.assertEqual((fund["industry"], fund["stage"]), (Company.Industry.INVESTING, ""))
        with self.assertRaises(AIError):
            scout_ai.parse_profile("not json")

    def test_when_the_ai_fails_yc_data_is_used(self):
        self.yc_lead()
        self.web({f"{YC}/companies/acme/jobs": yc_jobs_page("acme", yc_job("acme", 1, "Chief of Staff"))})
        self.ai(AIError("down"))
        self.run_scout(use_ai=True)
        company = Company.objects.get()
        self.assertEqual((company.stage, company.industry), (Company.Stage.SEED, Company.Industry.FINTECH))
        self.assertIn("AI look-up skipped", ScoutLead.objects.get().reason)

    def test_falls_back_to_json_in_the_text_when_the_answer_format_is_refused(self):
        self.ai(AIError("format not supported", status=400), "Here you go:\n```json\n" + json.dumps(self.PROFILE) + "\n```")
        profile = scout_ai.look_up_company("Acme", "https://acme.example.org")
        self.assertEqual(profile["stage"], "series_a")

    def test_no_second_paid_call_after_a_timeout(self):
        ai = self.ai(AIError("timed out"))
        with self.assertRaises(AIError):
            scout_ai.look_up_company("Acme", "https://acme.example.org")
        self.assertEqual(ai.call_count, 1)


@override_settings(OPENROUTER_API_KEY="test-key")
class NewsSearchTests(ScoutTestCase):
    def test_news_leads_are_checked_against_the_careers_page_the_ai_found(self):
        self.web({"https://boards-api.greenhouse.io/v1/boards/nova/jobs?content=true": json.dumps({"jobs": [
            {"title": "Strategy Associate", "absolute_url": "https://job-boards.greenhouse.io/nova/jobs/1",
             "location": {"name": "New York, NY"}, "first_published": "2026-12-01T10:00:00Z"}]}).encode()})
        self.ai(
            {"startups": [
                {"name": "Nova Health", "website": "novahealth.example.org", "news": "Raised a $4M seed round in Nov 2026"},
                {"name": "Ghost", "website": "http://127.0.0.1", "news": "made up"},
                {"name": "", "website": "https://noname.example.org", "news": "no name"},
                {"name": "Nova Health again", "website": "https://www.novahealth.example.org", "news": "duplicate"},
            ]},
            {"stage": "seed", "industry": "health", "location": "New York, NY", "description": "Care navigation.",
             "careers_url": "https://job-boards.greenhouse.io/nova", "is_vc_fund": False},
        )
        summary = self.run_scout(sources={"news"}, topics=["healthcare"], use_ai=True)
        self.assertEqual((summary["new_leads"], summary["added"]), (1, 1))
        lead = ScoutLead.objects.get()
        self.assertEqual(lead.found_via, Company.Discovery.WEB_SEARCH)
        self.assertIn("Raised a $4M seed round", lead.found_because)
        company = Company.objects.get()
        self.assertEqual((company.name, company.stage, company.careers_url),
                         ("Nova Health", "seed", "https://job-boards.greenhouse.io/nova"))
        self.assertEqual(list(company.jobs.values_list("title", flat=True)), ["Strategy Associate"])

    def test_careers_page_we_cant_read_yet_is_rejected_with_the_reason(self):
        self.web({})
        self.ai({"startups": [{"name": "Nova", "website": "https://nova.example.org", "news": "seed"}]},
                {"stage": "seed", "industry": "health", "location": "", "description": "", "careers_url": "",
                 "is_vc_fund": False})
        self.run_scout(sources={"news"}, topics=["healthcare"], use_ai=True)
        self.assertIn("no job board we can read on its website yet", ScoutLead.objects.get().reason)

    def test_news_search_needs_the_ai(self):
        summary = self.run_scout(sources={"news"}, topics=["fintech"], use_ai=False)
        self.assertIn("News search skipped", summary["problems"][0])

    def test_a_failed_search_is_reported_not_fatal(self):
        self.ai(AIError("down"))
        summary = self.run_scout(sources={"news"}, topics=["fintech"], use_ai=True)
        self.assertIn("Web search for fintech startups failed", summary["problems"][0])


class ScoutCommandTests(ScoutTestCase):
    def test_runs_yc_without_the_ai_when_no_key_is_set(self):
        self.web({scout.YC_DIRECTORY_URL: json.dumps([directory_entry("Acme", "acme")]).encode(),
                  f"{YC}/companies/acme/jobs": yc_jobs_page("acme", yc_job("acme", 1, "Chief of Staff"))})
        out = StringIO()
        call_command("scout_companies", "--since-year", "2024", stdout=out)
        text = out.getvalue()
        self.assertIn("running without the AI", text)
        self.assertIn("+ Acme: added", text)
        self.assertIn("Done: 1 new leads found; checked 1: 1 added (1 jobs)", text)

    def test_bad_sources_option(self):
        with self.assertRaises(CommandError):
            call_command("scout_companies", "--sources", "linkedin", stdout=StringIO())

    def test_yc_directory_down_is_reported(self):
        self.web({})
        out = StringIO()
        call_command("scout_companies", "--sources", "yc", stdout=out)
        self.assertIn("could not read the YC directory", out.getvalue())


class YCTagTests(TestCase):
    def test_short_yc_label(self):
        for batch, label in [("Winter 2026", "YC W26"), ("Fall 2025", "YC F25"), ("Summer 2024", "YC S24"),
                             ("S24", "YC S24"), ("", "")]:
            self.assertEqual(Company(yc_batch=batch).yc_label, label)

    def test_yc_tag_on_job_and_company_pages(self):
        company = Company.objects.create(name="Acme", yc_batch="Fall 2026", discovered_via=Company.Discovery.YC)
        other = Company.objects.create(name="Plain Co")
        job = Job.objects.create(company=company, title="Chief of Staff", location="NYC", posted_date=TODAY,
                                 apply_url=f"{YC}/companies/acme/jobs/1-x", source=Job.Source.YC)
        Job.objects.create(company=other, title="Ops Lead", location="NYC", posted_date=TODAY, apply_url="https://x.example.org/1")
        for url in ["/jobs/", f"/jobs/{job.pk}/", f"/companies/{company.pk}/", "/companies/"]:
            page = self.client.get(url).content.decode()
            self.assertEqual(page.count('class="tag tag-yc">YC F26<'), 1, url)
        self.assertIn("Fall 2026 batch", self.client.get(f"/companies/{company.pk}/").content.decode())


class PoliteDownloadTests(SimpleTestCase):
    """The real download(), with urlopen faked: waits between YC requests and backs off on HTTP 429."""

    def http_429(self, url, retry_after="5"):
        from email.message import Message
        from urllib.error import HTTPError
        headers = Message()
        headers["Retry-After"] = retry_after
        return HTTPError(url, 429, "Too Many Requests", headers, None)

    def ok(self, body=b"{}"):
        from unittest.mock import MagicMock
        response = MagicMock()
        response.__enter__.return_value.read.return_value = body
        return response

    def test_waits_as_asked_then_retries_once(self):
        from jobs import job_boards
        url = "https://api.ashbyhq.com/posting-api/job-board/acme"
        with patch("jobs.job_boards.urlopen", side_effect=[self.http_429(url), self.ok(b"done")]), \
                patch("jobs.job_boards.time.sleep") as sleep:
            self.assertEqual(job_boards.download(url), b"done")
        sleep.assert_called_once_with(5.0)

    def test_gives_up_after_the_second_429(self):
        from jobs import job_boards
        url = "https://api.ashbyhq.com/posting-api/job-board/acme"
        with patch("jobs.job_boards.urlopen", side_effect=[self.http_429(url, "999"), self.http_429(url)]), \
                patch("jobs.job_boards.time.sleep") as sleep, self.assertRaises(job_boards.RateLimited):
            job_boards.download(url)
        sleep.assert_called_once_with(job_boards.MAX_RETRY_AFTER_SECONDS)  # never waits longer than a minute

    def test_waits_between_two_yc_requests(self):
        from jobs import job_boards
        job_boards._last_request.clear()
        with patch("jobs.job_boards.urlopen", side_effect=[self.ok(), self.ok(), self.ok()]), \
                patch("jobs.job_boards.time.sleep") as sleep, \
                patch("jobs.job_boards.time.monotonic", side_effect=[100.0, 100.0, 100.5, 102.0, 500.0, 500.0]):
            job_boards.download(f"{YC}/companies/a/jobs")
            job_boards.download(f"{YC}/companies/b/jobs")
            job_boards.download("https://api.ashbyhq.com/posting-api/job-board/acme")  # other sites: no wait
        sleep.assert_called_once_with(1.5)


class SlowDownTests(ScoutTestCase):
    def test_scout_stops_and_keeps_the_startup_for_next_run(self):
        from .job_boards import RateLimited
        self.lead("Acme", "acme.example.org", yc_slug="acme")
        self.lead("Beta", "beta.example.org", yc_slug="beta")
        self.web({})
        with patch("jobs.scout.fetch_jobs", side_effect=RateLimited("www.ycombinator.com asked us to slow down")):
            summary = self.run_scout()
        self.assertEqual(summary["checked"], 0)
        self.assertIn("Stopped early", summary["problems"][0])
        self.assertEqual(set(ScoutLead.objects.values_list("status", flat=True)), {ScoutLead.Status.NEW})

    def test_import_keeps_yc_descriptions_and_skips_yc_after_a_429(self):
        from .job_boards import RateLimited
        acme = Company.objects.create(name="Acme", careers_url=f"{YC}/companies/acme/jobs")
        Company.objects.create(name="Beta", careers_url=f"{YC}/companies/beta/jobs")
        Job.objects.create(company=acme, title="Chief of Staff", location="NYC", posted_date=TODAY, source=Job.Source.YC,
                           apply_url=f"{YC}/companies/acme/jobs/1-x", description="<p>Saved before</p>")
        pages = {f"{YC}/companies/acme/jobs": yc_jobs_page("acme", yc_job("acme", 1, "Chief of Staff"))}
        fake = FakeWeb(pages)

        def web(url, **kwargs):
            if "beta" in url:
                raise RateLimited("www.ycombinator.com asked us to slow down (HTTP 429)")
            return fake(url, **kwargs)

        out = StringIO()
        with patch("jobs.job_boards.download", side_effect=web):
            call_command("import_jobs", stdout=out)
        self.assertNotIn(f"{YC}/companies/acme/jobs/1-x", fake.visited)  # description not downloaded again
        self.assertEqual(Job.objects.get().description, "<p>Saved before</p>")
        self.assertIn("Beta: www.ycombinator.com asked us to slow down", out.getvalue())


class PrivateAddressTests(SimpleTestCase):
    """Addresses from YC or the AI must never make our server read its own network."""

    def resolves_to(self, ip):
        return patch("jobs.job_boards.socket.getaddrinfo", return_value=[(2, 1, 6, "", (ip, 0))])

    def test_private_and_local_addresses_are_refused(self):
        from jobs import job_boards
        for ip in ["127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "::1", "fd00::1"]:
            with self.resolves_to(ip), self.assertRaises(job_boards.PrivateAddress, msg=ip):
                job_boards.check_public("https://sneaky.example.org/careers")
        with self.resolves_to("93.184.215.14"):
            job_boards.check_public("https://acme.example.org/careers")  # a public address is fine

    def test_download_never_opens_a_private_address(self):
        from jobs import job_boards
        with self.resolves_to("10.0.0.5"), patch.object(job_boards._opener, "open") as opened, \
                self.assertRaises(JobBoardError):
            job_boards.download("https://sneaky.example.org/careers")
        opened.assert_not_called()

    def test_redirects_are_checked_too(self):
        from jobs import job_boards
        from urllib.request import Request
        handler = job_boards._CheckedRedirects()
        with self.resolves_to("127.0.0.1"), self.assertRaises(job_boards.PrivateAddress):
            handler.redirect_request(Request("https://acme.example.org"), None, 302, "Found", {}, "http://internal.example.org/")
        with self.assertRaises(job_boards.PrivateAddress):
            handler.redirect_request(Request("https://acme.example.org"), None, 302, "Found", {}, "file:///etc/passwd")


class QuickStartUpImportTests(TestCase):
    def test_quick_mode_short_timeouts_no_waiting_few_descriptions(self):
        from jobs import job_boards
        calls = []

        def web(url, **options):
            calls.append((url, options))
            if url.endswith("/jobs"):
                return yc_jobs_page("acme", *[yc_job("acme", i, f"Chief of Staff {i}") for i in range(5)])
            return yc_job_page("About the role")

        with patch("jobs.job_boards.download", side_effect=web):
            job_boards.fetch_jobs(Job.Source.YC, "acme", quick=True)
        self.assertEqual(len(calls), 1 + job_boards.QUICK_YC_DESCRIPTIONS)
        self.assertTrue(all(o["timeout"] == job_boards.QUICK_TIMEOUT_SECONDS and o["wait_if_asked"] is False
                            for _, o in calls))

    def test_quick_download_does_not_wait_when_asked_to_slow_down(self):
        from email.message import Message
        from urllib.error import HTTPError
        from jobs import job_boards
        error = HTTPError("https://api.ashbyhq.com/x", 429, "Too Many Requests", Message(), None)
        with patch("jobs.job_boards.urlopen", side_effect=[error]), patch("jobs.job_boards.time.sleep") as sleep, \
                self.assertRaises(job_boards.RateLimited):
            job_boards.download("https://api.ashbyhq.com/x", wait_if_asked=False)
        sleep.assert_not_called()

    def test_seed_import_uses_quick_mode_and_a_broken_board_goes_to_the_back(self):
        broken = Company.objects.create(name="Broken", careers_url="https://jobs.ashbyhq.com/broken")
        Company.objects.create(name="No Page")  # no careers page: still part of the run (its imported jobs close)
        seen = []

        def fetch(provider, board, **options):
            seen.append(options)
            raise JobBoardError("could not download")

        with patch("jobs.management.commands.import_jobs.fetch_jobs", side_effect=fetch):
            call_command("import_jobs", max_seconds=30, stdout=StringIO())
        self.assertEqual(seen, [{"quick": True}])
        broken.refresh_from_db()
        self.assertIsNotNone(broken.jobs_refreshed_at)  # tried: no longer first in line next time


class MarkdownListTests(SimpleTestCase):
    def test_blank_lines_between_bullets_keep_one_list(self):
        self.assertEqual(markdown_to_html("- one\n\n- two\n\nAfter"), "<ul><li>one</li><li>two</li></ul><p>After</p>")


class DryRunTests(TestCase):
    def test_dry_run_changes_nothing_even_for_failed_boards(self):
        broken = Company.objects.create(name="Broken", careers_url="https://jobs.ashbyhq.com/broken")
        with patch("jobs.management.commands.import_jobs.fetch_jobs", side_effect=JobBoardError("down")):
            call_command("import_jobs", "--dry-run", stdout=StringIO())
        broken.refresh_from_db()
        self.assertIsNone(broken.jobs_refreshed_at)


class LogoDownloadTests(SimpleTestCase):
    def test_logo_from_a_private_address_is_refused(self):
        from jobs import tints
        with override_settings(TESTING=False), \
                patch("jobs.job_boards.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("169.254.169.254", 0))]), \
                patch.object(__import__("jobs.job_boards", fromlist=["_opener"])._opener, "open") as opened, \
                self.assertRaises(tints.TintError):
            tints.fetch_image("https://logos.example.org/acme.png")
        opened.assert_not_called()
