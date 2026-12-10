"""End-to-end browser tests: a real Chromium drives the site like a student would (issue #125).

They start a throwaway copy of the site with made-up jobs, then click through it at phone (375px) and laptop (1280px)
size, checking that every control works, nothing scrolls sideways, the browser logs no errors, and axe-core finds
no serious or critical accessibility problems.

Run them (not part of the normal `python manage.py test`, which stays fast and needs no browser):

    pip install -r requirements-e2e.txt && python -m playwright install chromium
    python manage.py test e2e --pattern="e2e_*.py"

No outside services: requests to anything but this test server and the page's fonts/CSS CDNs are blocked, the AI key
is blank in tests, and the graded A/B page is never opened.
"""

import os
import re
from datetime import date, timedelta
from urllib.parse import urlsplit

from django.contrib.staticfiles.testing import StaticLiveServerTestCase

from jobs.models import Company, Job

# Playwright's sync API runs an event loop in this thread; Django's database calls from the test are still synchronous.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")

from axe_playwright_python.sync_playwright import Axe  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

PHONE = {"viewport": {"width": 375, "height": 812}, "is_mobile": True, "has_touch": True}
LAPTOP = {"viewport": {"width": 1280, "height": 800}}
SIZES = {"phone": PHONE, "laptop": LAPTOP}
# The pages load fonts and Pico CSS from these CDNs; everything else outside the test server is blocked.
ALLOWED_HOSTS = {"fonts.googleapis.com", "fonts.gstatic.com", "cdn.jsdelivr.net"}
PASSWORD = "e2e-local-pass-4821"
LOCATIONS = ["New York, NY", "New York City (Remote)", "San Francisco, CA", "London, UK", "Remote (US)",
             "New York, NY (HQ) (Remote)", "Boston, MA"]
ROLES = [Job.RoleType.PRODUCT, Job.RoleType.STRATEGY, Job.RoleType.OPERATIONS, Job.RoleType.OTHER]


class BrowserTestCase(StaticLiveServerTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch()
        cls.axe = Axe()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()
        super().tearDownClass()

    def setUp(self):
        stages = [Company.Stage.SEED, Company.Stage.SERIES_A, Company.Stage.SERIES_B_PLUS]
        # Websites on .test, not example.com: "For you" leaves out example.com companies as fake demo ones (#91).
        companies = [Company.objects.create(name=f"E2E Startup {i}", website=f"https://e2e-startup-{i}.test",
                                            description="A made-up startup for browser tests.", stage=stages[i % 3])
                     for i in range(4)]
        for i in range(32):  # enough jobs that the list scrolls on every screen
            Job.objects.create(company=companies[i % 4], title=f"{ROLES[i % 4].label} role {i}",
                               location=LOCATIONS[i % len(LOCATIONS)], role_type=ROLES[i % 4],
                               posted_date=date(2026, 12, 1) - timedelta(days=i),
                               apply_url=f"https://e2e-startup-{i % 4}.test/careers/{i}")
        self.problems = []

    # ---------- helpers ----------

    def open_page(self, size):
        context = self.browser.new_context(**SIZES[size])
        context.set_default_timeout(10000)
        self.addCleanup(context.close)
        page = context.new_page()
        server = urlsplit(self.live_server_url).netloc

        def only_local(route):
            host = urlsplit(route.request.url).netloc
            if host == server or host in ALLOWED_HOSTS:
                route.continue_()
            else:
                route.abort()

        page.route("**/*", only_local)
        page.on("pageerror", lambda error: self.problems.append(f"JavaScript error on {page.url}: {error}"))
        # Blocked outside requests log "Failed to load resource", so those console lines are ignored; real errors from
        # our own server (a missing CSS file, a 500 on a background request) are caught by status code instead.
        page.on("console", lambda msg: msg.type == "error" and "Failed to load resource" not in msg.text
                and self.problems.append(f"Console error on {page.url}: {msg.text}"))
        page.on("response", lambda r: urlsplit(r.url).netloc == server and r.status >= 400
                and r.request.resource_type != "document"
                and self.problems.append(f"HTTP {r.status} for {r.url} (on {page.url})"))
        return page

    def go(self, page, path):
        response = page.goto(self.live_server_url + path, wait_until="load")
        return response.status

    def path(self, page):
        parts = urlsplit(page.url)
        return parts.path + (f"?{parts.query}" if parts.query else "")

    def wait_for_address(self, page, text, seconds=15):
        """Wait until the page address contains `text` (filters reload the page by themselves)."""
        for _ in range(seconds * 4):
            if text in page.url:
                page.wait_for_load_state("load")
                return
            page.wait_for_timeout(250)
        self.fail(f"the address never contained {text!r} (it is {page.url})")

    def count(self, page):
        found = re.search(r"(\d+) open roles?", page.inner_text("main"))
        return int(found.group(1)) if found else None

    def check_page(self, page, label):
        """No sideways scroll, and no serious or critical accessibility problems."""
        sideways = page.evaluate("""() => document.documentElement.scrollWidth > innerWidth + 1
            && [...document.querySelectorAll('body *')].some(e => e.getBoundingClientRect().right > innerWidth + 1
               && getComputedStyle(e).position !== 'fixed' && !e.closest('[class*=ticker]'))""")
        self.assertFalse(sideways, f"{label}: the page scrolls sideways")
        result = self.axe.run(page)
        bad = [f"{v['id']} ({v['impact']}): {v['help']}" for v in result.response["violations"]
               if v["impact"] in ("serious", "critical")]
        self.assertEqual(bad, [], f"{label}: accessibility problems")

    def sign_up(self, page, name):
        self.go(page, "/signup/")
        page.fill("input[name=email]", f"{name}@example.com")
        page.fill("input[name=password1]", PASSWORD)
        page.fill("input[name=password2]", PASSWORD)
        page.locator("main button[type=submit]").first.click()
        page.wait_for_load_state("load")

    def tearDown(self):
        self.assertEqual(self.problems, [], "the browser reported errors")


class PublicPagesTests(BrowserTestCase):
    def test_every_public_page_works_on_phone_and_laptop(self):
        job = Job.objects.first()
        pages = ["/", "/jobs/", "/jobs/?role=product&location=new-york", f"/jobs/{job.pk}/", "/companies/",
                 f"/companies/{job.company.pk}/", "/login/", "/signup/"]
        for size in SIZES:
            page = self.open_page(size)
            for path in pages:
                with self.subTest(size=size, path=path):
                    self.assertEqual(self.go(page, path), 200)
                    self.check_page(page, f"{size} {path}")
            with self.subTest(size=size, path="unknown page"):
                self.assertEqual(self.go(page, "/no-such-page/"), 404)
                self.assertIn("Prospect", page.title())

    def test_filters_search_and_clear(self):
        for size in SIZES:
            page = self.open_page(size)
            self.go(page, "/jobs/")
            total = self.count(page)
            self.assertEqual(total, 32)
            with self.subTest(size=size, control="role chip"):
                page.locator("main label.chip:has-text('Strategy')").first.click()
                self.wait_for_address(page, "role=strategy")
                self.assertIn("role=strategy", page.url)
                self.assertEqual(self.count(page), 8)
            with self.subTest(size=size, control="location place"):
                self.go(page, "/jobs/")
                page.select_option("select[name=location]", "new-york")
                self.wait_for_address(page, "location=new-york")
                self.assertIn("location=new-york", page.url)
                self.assertEqual(self.count(page), 14)  # 3 of the 7 spellings are New York (#117)
            with self.subTest(size=size, control="search"):
                self.go(page, "/jobs/")
                page.fill("main input[name=q]", "role 1")
                page.keyboard.press("Enter")
                self.wait_for_address(page, "q=role+1")
                self.assertIn("q=role+1", page.url)
                self.assertLess(self.count(page), total)
            with self.subTest(size=size, control="clear filters"):
                page.locator("#clear-filters").click()
                page.wait_for_load_state("load")
                self.wait_for_address(page, "/jobs/")
                self.assertEqual(self.path(page), "/jobs/")
                self.assertEqual(self.count(page), total)
            with self.subTest(size=size, control="job page and Apply"):
                page.locator("main a.stretched").nth(2).click()
                page.wait_for_load_state("load")
                self.assertRegex(urlsplit(page.url).path, r"^/jobs/\d+/$")  # job links carry ?back= (the way back)
                apply = page.locator("a:has-text('Apply')").first
                self.assertEqual(apply.get_attribute("target"), "_blank")
                self.assertRegex(apply.get_attribute("href"), r"^https://e2e-startup-\d\.test/careers/\d+$")


class StudentJourneyTests(BrowserTestCase):
    def test_sign_up_save_track_profile_and_log_out(self):
        for size in SIZES:
            page = self.open_page(size)
            with self.subTest(size=size, step="sign up"):
                self.sign_up(page, f"student-{size}")
                self.assertEqual(self.path(page), "/profile/")  # new accounts start on "My search" (#131)

            with self.subTest(size=size, step="save keeps your place (#116)"):
                self.go(page, "/jobs/?view=all")
                button = page.locator("main form.save-form button").nth(20)
                title = button.get_attribute("aria-label").removeprefix("Save ")
                button.scroll_into_view_if_needed()
                before = page.evaluate("scrollY")
                self.assertGreater(before, 300)
                button.click()
                page.wait_for_load_state("load")
                self.assertGreater(page.evaluate("scrollY"), before / 2)
                self.assertTrue(page.locator(f"a[aria-label='Saved: {title}. View your saved jobs']").is_visible())

            with self.subTest(size=size, step="tracker: move a card"):
                self.go(page, "/tracker/")
                self.assertIn(title, page.inner_text("main"))
                move = page.locator("button:has-text('Move')")
                if move.first.is_visible():  # without JavaScript: pick, then press Move (a normal form post)
                    page.select_option("select[name=status]", label="Applied")
                    with page.expect_navigation():
                        move.first.click()
                else:  # with JavaScript: picking saves at once in the background; wait for that save to finish
                    with page.expect_response(lambda r: r.request.method == "POST" and "/status/" in r.url) as saved:
                        page.select_option("select[name=status]", label="Applied")
                    self.assertEqual(saved.value.status, 200)
                self.go(page, "/tracker/")
                self.assertEqual(page.locator("select[name=status]").first.input_value(), "applied")
                self.check_page(page, f"{size} tracker")

            with self.subTest(size=size, step="profile"):
                self.go(page, "/profile/")
                page.fill("textarea[name=about]", "Product or strategy role at a seed-stage startup in New York.")
                page.locator("form:has(textarea[name=about]) button[type=submit]").click()
                page.wait_for_load_state("load")
                # Toggle chips (Dec 7): tap "Product" under Role; it saves in the background and comes back ticked.
                chips = "#toggle-role form.toggle-form button.toggle-chip"
                chip = f"{chips}:has-text('Product')"
                self.assertEqual(page.locator(chip).get_attribute("aria-pressed"), "false")
                page.locator(chip).click()
                page.locator(f"{chips}[aria-pressed=true]:has-text('Product')").wait_for()
                self.go(page, "/profile/")  # and it is still ticked after a reload
                self.assertEqual(page.locator(chip).get_attribute("aria-pressed"), "true")
                self.check_page(page, f"{size} profile")

            with self.subTest(size=size, step="For you fails politely without the AI"):
                self.go(page, "/recommendations/")
                page.get_by_text("Sorry, we couldn't get recommendations right now").first.wait_for()
                self.assertNotRegex(page.inner_text("main"), r"Traceback|Server Error")
                self.check_page(page, f"{size} For you")

            with self.subTest(size=size, step="log out"):
                page.locator("button:has-text('Log out'), button[aria-label='Log out']").locator("visible=true").first.click()
                page.wait_for_load_state("load")
                self.go(page, "/profile/")  # needs a login (logged out, /tracker/ shows an explainer instead, #129)
                self.assertTrue(self.path(page).startswith("/login/"))
