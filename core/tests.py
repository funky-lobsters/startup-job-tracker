import os
import re
from datetime import date, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import OperationalError
from django.template.loader import get_template
from django.test import Client, TestCase, override_settings
from django.urls import path, reverse

from jobs.models import Company, Job


class HomePageTests(TestCase):
    def test_home_page_loads_for_anonymous_visitor(self):
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "You are logged in as")
        self.assertContains(response, f'href="{reverse("signup")}"')

    def test_home_page_shows_logged_in_user(self):
        user = get_user_model().objects.create_user(email="alice@example.com", password="s3cure-pass-123")
        self.client.force_login(user)
        response = self.client.get(reverse("home"))
        self.assertContains(response, "You are logged in as")
        self.assertContains(response, "alice@example.com")

    def test_layout_is_mobile_friendly(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, 'name="viewport"')
        self.assertContains(response, "pico")


class ThemeAndNavigationTests(TestCase):
    """The Prospect theme and menu shared by every page (issue #70)."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(email="nav@example.com", password="s3cure-pass-123")

    def test_site_is_called_prospect_and_loads_fonts_and_stylesheet(self):
        html = self.client.get(reverse("home")).content.decode()
        self.assertIn("<title>Prospect</title>", html)
        self.assertIn('class="wordmark"', html)
        self.assertIn("/static/css/prospect.css", html)
        self.assertIn("family=Inter+Tight", html)
        self.assertIn('data-theme="light"', html)  # light mode only
        self.assertNotIn("Funky Lobsters", html)

    def test_stylesheet_is_served(self):
        from django.contrib.staticfiles import finders

        path = finders.find("css/prospect.css")
        self.assertIsNotNone(path)
        with open(path) as f:
            css = f.read()
        for token in ["#0B0D10", "#00356B", "#F4F6F9", "Inter Tight"]:
            self.assertIn(token, css)

    def test_site_icon_is_linked_and_served(self):
        # #96: a Prospect "P" in browser tabs and bookmarks, on every page built on base.html (Home included).
        from django.contrib.staticfiles import finders

        for url in [reverse("home"), reverse("jobs:list"), reverse("login")]:
            html = self.client.get(url).content.decode()
            self.assertIn('<link rel="icon" href="/static/img/favicon.svg" type="image/svg+xml">', html, url)
            self.assertIn('<link rel="icon" href="/static/img/favicon-32.png" type="image/png" sizes="32x32">', html, url)
        with open(finders.find("img/favicon.svg")) as f:
            self.assertIn("<svg", f.read())
        with open(finders.find("img/favicon-32.png"), "rb") as f:
            self.assertEqual(f.read(24)[16:24], (32).to_bytes(4, "big") * 2)  # PNG header: 32 x 32 pixels
        response = self.client.get("/static/img/favicon.svg")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/svg+xml")
        b"".join(response.streaming_content)  # read it to the end so the file is closed
        # Old-style /favicon.ico requests (bots, some browsers) go to the PNG instead of a 404.
        self.assertRedirects(self.client.get("/favicon.ico"), "/static/img/favicon-32.png", fetch_redirect_response=False)

    def test_menu_has_five_items_in_top_menu_and_tab_bar(self):
        self.client.force_login(self.user)
        html = self.client.get(reverse("jobs:list")).content.decode()
        for name in ["home", "jobs:list", "jobs:company_list", "recommendations:list", "tracker:list"]:
            # once in the floating top menu (Home = the wordmark), once in the phone tab bar
            self.assertGreaterEqual(html.count(f'href="{reverse(name)}"'), 2, name)
        self.assertIn('<header class="float-nav">', html)
        self.assertIn('class="tabbar"', html)
        self.assertNotIn('class="sidebar"', html)  # Dec 11: one menu everywhere, no sidebar

    def test_every_page_uses_the_same_floating_menu_as_home(self):
        """Dec 11 UX check: the layout no longer jumps from Home's top bar to a sidebar on the first click."""
        self.client.force_login(self.user)
        def menu(path):
            html = self.client.get(path, follow=True).content.decode()
            return re.sub(r'\s+aria-current="page"|name="csrfmiddlewaretoken" value="[^"]+"', "",
                          html.split('<header class="float-nav">', 1)[1].split("</header>", 1)[0])
        home = menu(reverse("home"))
        for path in [reverse("jobs:list"), reverse("jobs:company_list"), reverse("recommendations:list"),
                     reverse("tracker:list"), reverse("profiles:edit"), "/no-such-page/"]:
            with self.subTest(path=path):
                self.assertEqual(menu(path), home)

    def test_current_page_is_highlighted(self):
        self.client.force_login(self.user)
        cases = {
            reverse("jobs:list"): reverse("jobs:list"),
            reverse("jobs:company_list"): reverse("jobs:company_list"),
            reverse("tracker:list"): reverse("tracker:list"),
        }
        for page, active_href in cases.items():
            html = self.client.get(page).content.decode()
            current = re.findall(r'href="([^"]+)" aria-current="page"', html)
            self.assertEqual(set(current), {active_href}, page)
            self.assertEqual(len(current), 2, page)  # top menu and tab bar
        # On Home the wordmark is the Home link (not highlighted); its phone tab bar highlights Home.
        html = self.client.get(reverse("home")).content.decode()
        self.assertEqual(re.findall(r'href="([^"]+)" aria-current="page"', html), [reverse("home")])

    def test_logged_in_menu_has_profile_and_log_out(self):
        self.client.force_login(self.user)
        html = self.client.get(reverse("jobs:list")).content.decode()
        self.assertIn(f'href="{reverse("profiles:edit")}"', html)
        self.assertIn(f'action="{reverse("logout")}"', html)
        self.assertNotIn(f'href="{reverse("signup")}"', html.split('<main')[0].split('<header class="float-nav">')[1])

    def test_logged_out_menu_has_log_in_and_sign_up(self):
        html = self.client.get(reverse("jobs:company_list"), follow=True).content.decode()
        layout = html.split("<main")[0]  # the menus, not the page itself
        self.assertIn(f'href="{reverse("login")}"', layout)
        self.assertIn(f'href="{reverse("signup")}"', layout)
        self.assertNotIn(f'action="{reverse("logout")}"', layout)

    def test_home_menu_matches_the_other_pages_menu(self):
        """Issue #128: Home's floating menu has the same items, in the same order, as every other page's menu."""
        from core.context_processors import NAV_ITEMS

        def links(html, nav_start):
            nav = html.split(nav_start, 1)[1].split("</nav>", 1)[0]
            return [(href, re.sub(r"<[^>]+>.*", "", text, flags=re.S).strip())
                    for href, text in re.findall(r'<a[^>]* href="([^"]+)"[^>]*>(?:<svg.*?</svg>)?(.*?)</a>', nav, re.S)]

        expected = [(reverse(url_name), label) for _, label, url_name in NAV_ITEMS]
        for logged_in in [False, True]:
            with self.subTest(logged_in=logged_in):
                if logged_in:
                    self.client.force_login(self.user)
                home = self.client.get(reverse("home")).content.decode()
                other = self.client.get(reverse("jobs:list")).content.decode()
                # Every page: the wordmark is the Home link, then the rest of the list (same as the phone tab bar).
                for html in [home, other]:
                    wordmark = re.search(r'<header class="float-nav">\s*<a class="wordmark" href="([^"]+)"', html)
                    self.assertEqual(wordmark.group(1), reverse("home"))
                    self.assertEqual(links(html, '<nav class="float-links"'), expected[1:])
                self.assertEqual([href for href, _ in links(other, '<nav class="tabbar"')], [href for href, _ in expected])

    def test_log_out_button_works(self):
        self.client.force_login(self.user)
        self.client.post(reverse("logout"))
        self.assertNotIn("_auth_user_id", self.client.session)


class HomeNewestJobsTests(TestCase):
    """Issues #46 and #74: the home page shows the newest jobs, to everyone (public since #71)."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(email="seeker@example.com", password="s3cure-pass-123")
        self.company = Company.objects.create(name="Lanternfish Labs", stage=Company.Stage.SEED,
                                              description="Developer tools for data teams.")

    def make_jobs(self, count, company=None):
        # Job 1 is the oldest; job <count> is the newest.
        return [
            Job.objects.create(
                company=company or self.company,
                title=f"Role {i}",
                location=f"City {i}",
                posted_date=date(2026, 11, 1) + timedelta(days=i),
                apply_url=f"https://lanternfish-labs.example.com/careers/{i}",
            )
            for i in range(1, count + 1)
        ]

    def make_company_jobs(self, count):
        """One open job at each of <count> new companies. Company 1's job is the oldest, company <count>'s the newest."""
        return [
            Job.objects.create(
                company=Company.objects.create(name=f"Company {i}"),
                title=f"Job at {i}",
                location="New York",
                posted_date=date(2026, 11, 1) + timedelta(days=i),
                apply_url=f"https://company-{i}.example.com/careers/1",
            )
            for i in range(1, count + 1)
        ]

    def test_shows_the_newest_job_of_the_6_companies_that_posted_most_recently(self):
        # Issue #97: 7 companies, so the one that posted longest ago drops off.
        self.make_company_jobs(7)
        for logged_in in [False, True]:
            if logged_in:
                self.client.force_login(self.user)
            response = self.client.get(reverse("home"))
            shown = list(response.context["newest_jobs"])
            self.assertEqual([job.title for job in shown],
                             ["Job at 7", "Job at 6", "Job at 5", "Job at 4", "Job at 3", "Job at 2"])
            self.assertEqual(response.content.decode().count('class="job-card job"'), 6)
            self.assertNotContains(response, ">Job at 1<")

    def test_at_most_one_job_per_company(self):
        # Issue #97: two jobs from the same company make one card, the company's newest job.
        self.make_jobs(2)
        response = self.client.get(reverse("home"))
        self.assertEqual([job.title for job in response.context["newest_jobs"]], ["Role 2"])
        self.assertEqual(response.content.decode().count('class="job-card job"'), 1)
        self.assertNotContains(response, ">Role 1<")

    def test_fewer_than_6_companies_means_fewer_cards_without_repeats(self):
        self.make_jobs(8)  # Lanternfish Labs: 8 jobs, newest is Role 8
        other = Company.objects.create(name="Other Co")
        self.make_jobs(3, company=other)  # Other Co: 3 jobs, newest is Role 3
        response = self.client.get(reverse("home"))
        shown = list(response.context["newest_jobs"])
        self.assertEqual([(job.company.name, job.title) for job in shown],
                         [("Lanternfish Labs", "Role 8"), ("Other Co", "Role 3")])
        self.assertEqual(response.content.decode().count('class="job-card job"'), 2)
        # "See all" still counts every open job, not just the cards shown.
        self.assertContains(response, f'href="{reverse("jobs:list")}">See all 11 jobs</a>')

    def test_same_date_tie_within_a_company_the_higher_id_wins(self):
        # Job's ordering is (-posted_date, -id): on the same day, the job added last is the newest.
        first = Job.objects.create(company=self.company, title="First", location="NY", posted_date=date(2026, 11, 5),
                                   apply_url="https://lanternfish-labs.example.com/careers/a")
        second = Job.objects.create(company=self.company, title="Second", location="NY", posted_date=date(2026, 11, 5),
                                    apply_url="https://lanternfish-labs.example.com/careers/b")
        self.assertGreater(second.pk, first.pk)
        shown = list(self.client.get(reverse("home")).context["newest_jobs"])
        self.assertEqual(shown, [second])

    def test_same_date_tie_between_companies_is_broken_by_their_newest_job_id(self):
        # Ranking companies uses the id of each company's newest job, not the highest id of any of its jobs:
        # Old Co's highest id is on an older day, so it must not jump ahead of the companies tied on the latest day.
        old_co = Company.objects.create(name="Old Co")
        Job.objects.create(company=old_co, title="Old Co latest", location="NY", posted_date=date(2026, 11, 10),
                           apply_url="https://old.example.com/1")
        tied = self.make_company_jobs(6)
        Job.objects.filter(pk__in=[job.pk for job in tied]).update(posted_date=date(2026, 11, 10))
        Job.objects.create(company=old_co, title="Old Co older", location="NY", posted_date=date(2026, 11, 1),
                           apply_url="https://old.example.com/2")  # the highest id overall, but an older day
        shown = list(self.client.get(reverse("home")).context["newest_jobs"])
        self.assertEqual([job.title for job in shown],
                         ["Job at 6", "Job at 5", "Job at 4", "Job at 3", "Job at 2", "Job at 1"])

    def test_a_closed_newer_job_does_not_hide_the_company(self):
        older, newer = self.make_jobs(2)
        newer.is_open = False
        newer.save()
        shown = list(self.client.get(reverse("home")).context["newest_jobs"])
        self.assertEqual(shown, [older])

    def test_jobs_page_still_lists_every_job_from_the_same_company(self):
        self.make_jobs(3)
        html = self.client.get(reverse("jobs:list")).content.decode()
        for title in ["Role 1", "Role 2", "Role 3"]:
            self.assertIn(title, html)

    def test_each_card_shows_title_company_place_date_and_links_to_the_job(self):
        job = self.make_jobs(1)[0]
        html = self.client.get(reverse("home")).content.decode()
        self.assertIn(f'href="{reverse("jobs:detail", args=[job.pk])}">Role 1</a>', html)
        self.assertIn("Lanternfish Labs", html)
        self.assertIn("Developer tools for data teams.", html)
        self.assertIn("City 1 · ", html)
        self.assertIn('datetime="2026-11-02"', html)

    def test_see_all_link_counts_open_jobs(self):
        self.make_jobs(3)
        Job.objects.filter(title="Role 1").update(is_open=False)
        response = self.client.get(reverse("home"))
        self.assertContains(response, f'href="{reverse("jobs:list")}">See all 2 jobs</a>')

    def test_empty_state(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, "No jobs yet")
        self.assertNotContains(response, 'class="job-card')
        self.assertNotContains(response, "See all")
        self.assertNotContains(response, "Hiring now")

    def test_headline_search_and_role_chips(self):
        html = self.client.get(reverse("home")).content.decode()
        self.assertIn("Startup and VC jobs for Yale students", html)
        self.assertIn(f'action="{reverse("jobs:list")}"', html)
        self.assertIn('name="q"', html)
        for value in ["product", "operations", "strategy", "vc_investing"]:
            self.assertIn(f'href="{reverse("jobs:list")}?role={value}"', html)
        self.assertNotIn("?role=other", html)

    def test_role_chips_are_separate_pills_that_open_jobs_filtered_by_role(self):
        # #96: Pico draws any role="group" as one stretched bar with square inner corners; our CSS undoes that.
        from django.contrib.staticfiles import finders

        with open(finders.find("css/prospect.css")) as f:
            css = f.read()
        self.assertIn('.role-chips[role="group"] > .chip { flex: none; margin: 0; border-radius: 999px; }', css)
        html = self.client.get(reverse("home")).content.decode()
        links = re.findall(r'<a class="chip" href="([^"]+)">([^<]+)</a>', html)
        expected = [str(label) for value, label in Job.RoleType.choices if value != Job.RoleType.OTHER]
        self.assertEqual([label for _, label in links], expected)
        for href, label in links:
            value = href.split("role=")[1]
            jobs_page = self.client.get(href).content.decode()  # the Jobs list, with that role's chip switched on
            self.assertIn(f'name="role" value="{value}" checked>{label}', jobs_page, href)

    def test_latest_job_cards_paint_a_missing_logo_in_the_house_colour_on_phones(self):
        # #96 review: on phones the card's top shrinks to a 44px square (its tile is see-through), so the square itself
        # takes the letter colour when there's no logo, as the tiles do everywhere else.
        from django.contrib.staticfiles import finders

        self.make_jobs(1)
        html = self.client.get(reverse("home")).content.decode()
        colour = self.company.initial_tint  # no house colour: a light colour from the name
        self.assertIn(f'class="job-card-top tinted" style="--tint: #F4F6F9; --initial-tint: {colour}"', html)
        with open(finders.find("css/prospect.css")) as f:
            css = f.read()
        self.assertIn(".job-card-top.tinted:not(:has(img)) { background: var(--initial-tint, var(--tint)); }", css)

    def test_hiring_now_ticker_lists_companies_with_open_job_counts(self):
        busy = Company.objects.create(name="Busy Co", brand_tint="#E6EFFC")
        self.make_jobs(3, company=busy)
        self.make_jobs(1)
        Company.objects.create(name="No Jobs Co")
        html = self.client.get(reverse("home")).content.decode()
        self.assertIn("Hiring now", html)
        self.assertIn("▲ 3 open", html)
        self.assertIn("▲ 1 open", html)
        self.assertNotIn("No Jobs Co", html)
        self.assertLess(html.index("Busy Co"), html.index("Lanternfish Labs"))  # most open jobs first
        self.assertIn(f'href="{reverse("jobs:company_detail", args=[busy.pk])}"', html)
        self.assertIn('style="--tint: #E6EFFC; --initial-tint: #E6EFFC"', html)
        self.assertIn('aria-hidden="true"', html)  # the repeated copy for the loop is hidden from screen readers

    def test_golden_gate_photo_is_self_hosted_and_credited(self):
        html = self.client.get(reverse("home")).content.decode()
        self.assertIn("/static/img/home-golden-gate.webp", html)
        self.assertIn("/static/img/home-golden-gate-1200.webp", html)
        self.assertNotIn("images.unsplash.com", html)
        self.assertIn("Maarten van den Heuvel", html)

    def test_save_on_a_card(self):
        job = self.make_jobs(1)[0]
        html = self.client.get(reverse("home")).content.decode()
        self.assertIn(f'href="{reverse("signup")}?next=/"', html)  # logged out: sign up first
        self.client.force_login(self.user)
        html = self.client.get(reverse("home")).content.decode()
        self.assertIn(f'action="{reverse("tracker:save", args=[job.pk])}"', html)

    def test_logged_in_menu_and_status(self):
        self.client.force_login(self.user)
        html = self.client.get(reverse("home")).content.decode()
        self.assertIn(f'href="{reverse("tracker:list")}"', html)
        self.assertIn(f'action="{reverse("logout")}"', html)
        self.assertIn("You are logged in as", html)

    def test_uses_a_fixed_number_of_queries(self):
        self.make_jobs(5)
        self.client.force_login(self.user)
        # session, user, saved jobs, open job count, ticker companies, and 3 for "Latest jobs" (issue #97:
        # companies' newest dates, same-day tie-break, the chosen jobs with their companies), and their search profile
        # for the "tell us what you're looking for" banner (issue #131: one query, never more)
        with self.assertNumQueries(9):
            self.client.get(reverse("home"))
        self.make_jobs(20, company=Company.objects.create(name="More Co"))
        self.make_company_jobs(10)  # many companies: still no query per company (issue #97)
        with self.assertNumQueries(9):
            self.client.get(reverse("home"))


class HealthRealJobsTests(TestCase):
    def test_counts_only_open_imported_jobs(self):
        company = Company.objects.create(name="Acme Fake")
        common = {"company": company, "location": "NY", "posted_date": date(2026, 11, 30)}
        Job.objects.create(title="Imported open", apply_url="https://x.example.com/1", source=Job.Source.ASHBY, **common)
        Job.objects.create(title="Imported closed", apply_url="https://x.example.com/2", source=Job.Source.ASHBY,
                           is_open=False, **common)
        Job.objects.create(title="Demo", apply_url="https://x.example.com/3", **common)
        self.assertEqual(self.client.get(reverse("health")).json()["real_jobs"], 1)


class HealthPageTests(TestCase):
    """/health/ shows the running version and whether the database works (#43)."""

    def test_ok_with_render_commit_and_service(self):
        env = {"RENDER_GIT_COMMIT": "8610813abcdef0123456789", "RENDER_SERVICE_NAME": "funky-lobsters"}
        with mock.patch.dict(os.environ, env):
            response = self.client.get(reverse("health"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"status": "ok", "commit": "8610813", "service": "funky-lobsters", "database": "ok", "real_jobs": 0},
        )

    def test_unknown_commit_when_not_on_render(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("RENDER_GIT_COMMIT", None)
            os.environ.pop("RENDER_SERVICE_NAME", None)
            response = self.client.get(reverse("health"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["commit"], "unknown")
        self.assertEqual(response.json()["service"], "local")

    def test_database_error_returns_503_without_crashing_or_leaking(self):
        secret_detail = "could not connect to postgresql://user:SECRETPASS@db.example.com"
        with mock.patch("core.views.connection.cursor", side_effect=OperationalError(secret_detail)):
            with self.assertLogs("core.views", level="WARNING") as logs:
                response = self.client.get(reverse("health"))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["status"], "error")
        self.assertEqual(response.json()["database"], "error")
        self.assertNotIn("SECRETPASS", response.content.decode())
        self.assertNotIn("SECRETPASS", "\n".join(logs.output))

    def test_public_and_reveals_only_five_fields(self):
        response = self.client.get(reverse("health"))  # anonymous visitor, no login
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"status", "commit", "service", "database", "real_jobs"})
        self.assertIn("no-cache", response["Cache-Control"])

    def test_only_reads(self):
        self.assertEqual(self.client.post(reverse("health")).status_code, 405)


class PostedAgoTests(TestCase):
    """The "2 days ago"-style dates on job cards and rows (review follow-up from #85)."""

    def test_wording(self):
        from core.templatetags.prospect import posted_ago

        today = date(2026, 11, 20)
        cases = {
            today: "today",
            today + timedelta(days=1): "today",
            today - timedelta(days=1): "yesterday",
            today - timedelta(days=3): "3 days ago",
            today - timedelta(days=7): "1 week ago",
            today - timedelta(days=20): "2 weeks ago",
            date(2026, 10, 3): "Oct 3",
            date(2025, 10, 3): "Oct 3, 2025",
            None: "",
        }
        for day, expected in cases.items():
            self.assertEqual(posted_ago(day, today), expected, day)


# Test-only address that crashes on purpose, to check the "something went wrong" page (issue #119).
# Used only through override_settings(ROOT_URLCONF="core.tests") below; the real site never sees it.
def _broken_view(request):
    raise RuntimeError("Broken on purpose for a test")


urlpatterns = [path("broken/", _broken_view)]


@override_settings(DEBUG=False)
class ErrorPageTests(TestCase):
    """Our own "page not found" (404) and "something went wrong" (500) pages (issue #119)."""

    def test_unknown_address_shows_our_404_page(self):
        response = self.client.get("/this-page-does-not-exist/")
        self.assertEqual(response.status_code, 404)
        self.assertTemplateUsed(response, "404.html")
        self.assertContains(response, "We couldn't find that page", status_code=404)
        self.assertContains(response, f'href="{reverse("jobs:list")}"', status_code=404)
        self.assertContains(response, f'href="{reverse("home")}"', status_code=404)
        self.assertNotContains(response, "<h1>Not Found</h1>", status_code=404)  # not Django's plain page

    def test_404_uses_the_prospect_layout(self):
        html = self.client.get("/this-page-does-not-exist/").content.decode()
        self.assertIn("<title>Page not found · Prospect</title>", html)
        self.assertIn('class="wordmark"', html)
        self.assertIn('class="tabbar"', html)
        self.assertIn("/static/css/prospect.css", html)
        self.assertIn('name="viewport"', html)

    def test_404_for_a_missing_job(self):
        response = self.client.get(reverse("jobs:detail", args=[999999]))
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "We couldn't find that page", status_code=404)

    def test_404_for_logged_out_visitor_needs_no_database(self):
        with self.assertNumQueries(0):
            response = self.client.get("/this-page-does-not-exist/")
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, f'href="{reverse("login")}"', status_code=404)

    def test_404_for_logged_in_user(self):
        user = get_user_model().objects.create_user(email="lost@example.com", password="s3cure-pass-123")
        self.client.force_login(user)
        response = self.client.get("/this-page-does-not-exist/")
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "We couldn't find that page", status_code=404)
        self.assertContains(response, f'href="{reverse("profiles:edit")}"', status_code=404)

    def test_500_page_renders_on_its_own(self):
        # No request, no context, no database: it must work even when the rest of the site is broken.
        with self.assertNumQueries(0):
            html = get_template("500.html").render()
        self.assertIn("Something went wrong", html)
        self.assertIn('name="viewport"', html)
        self.assertIn('href="/"', html)
        self.assertNotIn("prospect.css", html)  # self-contained: its few styles are inline

    @override_settings(ROOT_URLCONF="core.tests")
    def test_crash_shows_our_500_page(self):
        client = Client(raise_request_exception=False)
        with self.assertLogs("django.request", level="ERROR"):
            response = client.get("/broken/")
        self.assertEqual(response.status_code, 500)
        self.assertContains(response, "Something went wrong", status_code=500)
        self.assertNotContains(response, "Broken on purpose", status_code=500)  # never show error details


class PagePhotoTests(TestCase):
    """Every page opens with a photo header like Jobs (issue #92); Home and the A/B test page keep their own layouts."""

    NEW_YORK = ("/static/img/jobs-new-york.webp", "/static/img/jobs-new-york-1200.webp",
                'alt="New York City skyline at golden hour"', 'href="https://unsplash.com/@mikechv"')
    GOLDEN_GATE = ("/static/img/home-golden-gate.webp", "/static/img/home-golden-gate-1200.webp",
                   'alt="Golden Gate Bridge and the San Francisco Bay"', 'href="https://unsplash.com/@mvdheuvel"')

    def setUp(self):
        self.user = get_user_model().objects.create_user(email="photo@example.com", password="s3cure-pass-123")
        self.company = Company.objects.create(name="Lanternfish Labs", stage=Company.Stage.SEED)
        self.job = Job.objects.create(company=self.company, title="Chief of Staff", location="New York, NY",
                                      role_type=Job.RoleType.STRATEGY, posted_date=date(2026, 11, 10),
                                      apply_url="https://lanternfish-labs.example.com/careers/cos")

    def assert_photo_header(self, url, photo, logged_in=False):
        if logged_in:
            self.client.force_login(self.user)
        response = self.client.get(url)
        self.client.logout()
        self.assertEqual(response.status_code, 200, url)
        html = response.content.decode()
        self.assertEqual(html.count('class="page-photo"'), 1, url)
        self.assertIn('<source media="(max-width: 640px)"', html)  # phones get the 1200px copy
        self.assertIn('decoding="async"', html)
        for snippet in photo:  # both files, the alt text and the photographer's credit link
            self.assertIn(snippet, html, url)
        self.assertIn('class="photo-credit"', html)
        self.assertIn("on <a href=\"https://unsplash.com/photos/", html)
        self.assertNotIn("images.unsplash.com", html)  # self-hosted, never hot-linked
        # The photo comes first, then the white sheet with the page and, at its end, the credit.
        self.assertLess(html.index('class="page-photo"'), html.index('class="sheet'))
        self.assertLess(html.index('<main id="content"'), html.index('class="page-photo"'))
        return html

    def test_logged_in_pages(self):
        for url in [reverse("recommendations:list"), reverse("tracker:list"), reverse("profiles:edit")]:
            with self.subTest(url=url):
                html = self.assert_photo_header(url, self.NEW_YORK, logged_in=True)
                self.assertIn('class="sheet photo-sheet"', html)

    def test_public_pages_logged_out(self):
        pages = [
            (reverse("recommendations:list"), self.NEW_YORK),  # the logged-out explainer
            (reverse("tracker:list"), self.NEW_YORK),
            (reverse("jobs:company_list"), self.NEW_YORK),
            (reverse("jobs:company_detail", args=[self.company.pk]), self.NEW_YORK),
            (reverse("jobs:detail", args=[self.job.pk]), self.NEW_YORK),
            (reverse("login"), self.NEW_YORK),
            (reverse("signup"), self.NEW_YORK),
            (reverse("password_reset"), self.NEW_YORK),
            (reverse("password_reset_done"), self.NEW_YORK),
            (reverse("password_reset_confirm", args=["bad", "link"]), self.NEW_YORK),
            (reverse("password_reset_complete"), self.NEW_YORK),
        ]
        for url, photo in pages:
            with self.subTest(url=url):
                html = self.assert_photo_header(url, photo)
                self.assertIn('class="sheet photo-sheet"', html)

    def test_job_and_company_header_sit_in_the_white_sheet(self):
        for url in [reverse("jobs:detail", args=[self.job.pk]), reverse("jobs:company_detail", args=[self.company.pk])]:
            with self.subTest(url=url):
                html = self.assert_photo_header(url, self.NEW_YORK)
                self.assertLess(html.index('class="sheet photo-sheet"'), html.index('class="profile-head'))

    def test_jobs_page_keeps_its_new_york_photo(self):
        html = self.assert_photo_header(reverse("jobs:list"), self.NEW_YORK)
        self.assertIn('class="sheet list-sheet"', html)
        self.assertIn("Mike Chavarri", html)

    def test_profile_logged_out_still_goes_to_log_in(self):
        response = self.client.get(reverse("profiles:edit"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_ab_test_page_has_no_photo(self):
        html = self.client.get(reverse("ab_page")).content.decode()
        self.assertNotIn("page-photo", html)
        self.assertNotIn("photo-credit", html)
        self.assertNotIn("/static/img/", html)

    def test_home_keeps_its_own_hero(self):
        html = self.client.get(reverse("home")).content.decode()
        self.assertNotIn('class="page-photo"', html)
        self.assertIn('class="home-photo"', html)

    @override_settings(DEBUG=False)
    def test_404_has_no_photo_even_for_a_missing_job(self):
        response = self.client.get(reverse("jobs:detail", args=[999999]))
        self.assertEqual(response.status_code, 404)
        self.assertNotContains(response, "page-photo", status_code=404)

    def test_every_photo_is_complete_and_self_hosted(self):
        from django.conf import settings

        from core.photos import PAGE_PHOTOS, PHOTOS

        for key, photo in PHOTOS.items():
            with self.subTest(photo=key):
                for name in ("file", "file_small"):
                    self.assertTrue(photo[name].endswith(".webp"))
                    self.assertTrue((settings.BASE_DIR / "static" / photo[name]).is_file(), photo[name])
                self.assertTrue(photo["alt"] and photo["title"] and photo["credit_name"])
                self.assertTrue(photo["credit_url"].startswith("https://unsplash.com/@"))
                self.assertTrue(photo["photo_url"].startswith("https://unsplash.com/photos/"))
        self.assertTrue(set(PAGE_PHOTOS.values()) <= set(PHOTOS))
        self.assertNotIn("home", PAGE_PHOTOS)  # home has its own hero
        self.assertNotIn("golden-gate", set(PAGE_PHOTOS.values()))  # the Golden Gate is Home's alone
        self.assertNotIn("ab_page", PAGE_PHOTOS)  # the A/B test page is never changed


class SavedJobsIconTests(TestCase):
    def test_saved_jobs_menu_uses_the_save_buttons_bookmark(self):
        from core.templatetags.prospect import ICONS
        self.assertEqual(ICONS["tracker"], ICONS["save"])
        page = self.client.get("/").content.decode()
        self.assertIn(f'd="{ICONS["save"]}"', page)  # drawn in the sidebar and the phone tab bar
