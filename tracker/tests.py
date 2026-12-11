"""Issue #28: save jobs to my application tracker and track their status."""

from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from jobs.models import Company, Job

from .models import SavedJob

User = get_user_model()
PASSWORD = "s3cure-pass-123"


class TrackerTestCase(TestCase):
    def setUp(self):
        self.me = User.objects.create_user(email="me@example.com", password=PASSWORD)
        self.other = User.objects.create_user(email="other@example.com", password=PASSWORD)
        company = Company.objects.create(name="Lanternfish Labs", stage=Company.Stage.SEED)
        self.pm = Job.objects.create(
            company=company, title="Product Manager", location="New York, NY", role_type=Job.RoleType.PRODUCT,
            posted_date=date(2026, 11, 10), apply_url="https://lanternfish-labs.example.com/careers/pm",
        )
        self.ops = Job.objects.create(
            company=company, title="Operations Lead", location="Remote", role_type=Job.RoleType.OPERATIONS,
            posted_date=date(2026, 11, 9), apply_url="https://lanternfish-labs.example.com/careers/ops",
        )
        self.client.force_login(self.me)

    def save(self, job, **data):
        return self.client.post(reverse("tracker:save", args=[job.pk]), data)


class SaveJobTests(TrackerTestCase):
    def test_jobs_list_has_save_button(self):
        response = self.client.get(reverse("jobs:list"))
        self.assertContains(response, f'action="{reverse("tracker:save", args=[self.pm.pk])}"')
        self.assertContains(response, "save-button", count=2)

    def test_save_adds_job_to_my_tracker(self):
        response = self.save(self.pm)
        self.assertRedirects(response, reverse("jobs:list"))
        saved = SavedJob.objects.get(user=self.me, job=self.pm)
        self.assertEqual(saved.status, SavedJob.Status.SAVED)

    def test_saved_job_shows_saved_instead_of_save(self):
        self.save(self.pm)
        response = self.client.get(reverse("jobs:list"))
        self.assertContains(response, "saved-label", count=1)
        self.assertNotContains(response, f'action="{reverse("tracker:save", args=[self.pm.pk])}"')
        self.assertContains(response, f'action="{reverse("tracker:save", args=[self.ops.pk])}"')  # not saved yet

    def test_saving_twice_does_not_duplicate(self):
        self.save(self.pm)
        self.save(self.pm)
        self.assertEqual(SavedJob.objects.filter(user=self.me, job=self.pm).count(), 1)

    def test_save_returns_to_the_filtered_list(self):
        response = self.save(self.pm, next="/jobs/?role=product")
        self.assertRedirects(response, "/jobs/?role=product")

    def test_save_comes_back_to_the_same_job_on_the_list(self):
        # Issue #116: the Save form sends the list address plus #job-<id>, so the browser scrolls back to that job.
        response = self.save(self.pm, next=f"/jobs/?role=product#job-{self.pm.pk}")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], f"/jobs/?role=product#job-{self.pm.pk}")

    def test_save_forms_point_back_to_their_job_and_rows_have_matching_ids(self):
        # Issue #116: on the Jobs list, Home and company pages, every Save form returns to its own row.
        self.client.force_login(self.me)
        pages = [reverse("jobs:list") + "?role=product", reverse("home"),
                 reverse("jobs:company_detail", args=[self.pm.company.pk])]
        for url in pages:
            html = self.client.get(url).content.decode()
            self.assertIn(f'id="job-{self.pm.pk}"', html, url)
            self.assertRegex(html, rf'name="next" value="[^"]*#job-{self.pm.pk}"', url)

    def test_save_never_redirects_to_another_site(self):
        response = self.save(self.pm, next="https://evil.example.com/")
        self.assertRedirects(response, reverse("jobs:list"))

    def test_save_unknown_job_is_not_found(self):
        response = self.client.post(reverse("tracker:save", args=[99999]))
        self.assertEqual(response.status_code, 404)

    def test_save_needs_a_post(self):
        response = self.client.get(reverse("tracker:save", args=[self.pm.pk]))
        self.assertEqual(response.status_code, 405)
        self.assertFalse(SavedJob.objects.exists())

    def test_saved_on_someone_elses_list_does_not_mark_mine(self):
        SavedJob.objects.create(user=self.other, job=self.pm)
        response = self.client.get(reverse("jobs:list"))
        self.assertNotContains(response, "saved-label")


class TrackerPageTests(TrackerTestCase):
    def test_url_is_tracker(self):
        self.assertEqual(reverse("tracker:list"), "/tracker/")

    def test_lists_my_saved_jobs_with_company_title_status_and_date(self):
        self.save(self.pm)
        response = self.client.get(reverse("tracker:list"))
        self.assertContains(response, "Product Manager")
        self.assertContains(response, "Lanternfish Labs")
        self.assertContains(response, "Saved <time")  # date saved
        # It's in the "Saved" column of the board.
        board = response.context["columns"]
        self.assertEqual([saved.job for saved in board[0][2]], [self.pm])

    def test_empty_tracker_points_to_jobs(self):
        response = self.client.get(reverse("tracker:list"))
        self.assertContains(response, 'id="empty-tracker"')
        self.assertContains(response, f'href="{reverse("jobs:list")}"')

    def test_shows_all_five_statuses(self):
        self.save(self.pm)
        response = self.client.get(reverse("tracker:list"))
        for label in ["Saved", "Applied", "Interviewing", "Offer", "Rejected"]:
            self.assertContains(response, f">{label}</option>")

    def test_nav_has_tracker_link(self):
        response = self.client.get(reverse("jobs:list"))
        self.assertRegex(response.content.decode(), rf'href="{reverse("tracker:list")}"[^>]*>.*?Saved jobs')

    def test_logged_out_visitor_sees_what_the_page_is_for(self):
        """Issue #129: no login wall. The page explains the board and asks the visitor to sign up."""
        SavedJob.objects.create(user=self.me, job=self.pm)
        self.client.logout()
        response = self.client.get(reverse("tracker:list"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "tracker/logged_out.html")
        self.assertContains(response, "<h1>Saved jobs</h1>", html=True)
        self.assertContains(response, "saved → applied → interviewing → offer")
        for label in ["Saved", "Applied", "Interviewing", "Offer"]:
            self.assertContains(response, f'<span class="status status-{label.lower()}">{label}</span>', html=True)
        self.assertContains(response, "Log in or sign up to save jobs and track them")
        self.assertContains(response, f'href="{reverse("signup")}?next=/tracker/"')
        self.assertContains(response, f'href="{reverse("login")}?next=/tracker/"')
        # Nobody's saved jobs, no forms that only work logged in.
        self.assertNotContains(response, "Product Manager")
        self.assertNotContains(response, 'id="tracker-board"')
        self.assertNotContains(response, "/status/")
        self.assertNotContains(response, "/remove/")

    def test_logged_out_page_needs_no_database(self):
        self.client.logout()
        with self.assertNumQueries(0):
            self.client.get(reverse("tracker:list"))

    def test_logged_out_buttons_still_need_login(self):
        saved = SavedJob.objects.create(user=self.me, job=self.pm)
        self.client.logout()
        for url in [reverse("tracker:save", args=[self.ops.pk]), reverse("tracker:status", args=[saved.pk]),
                    reverse("tracker:remove", args=[saved.pk])]:
            with self.subTest(url=url):
                response = self.client.post(url, {"status": "applied"})
                self.assertRedirects(response, f"{reverse('login')}?next={url}", fetch_redirect_response=False)
        saved.refresh_from_db()
        self.assertEqual(saved.status, SavedJob.Status.SAVED)
        self.assertEqual(SavedJob.objects.count(), 1)

    def test_fixed_number_of_queries(self):
        for job in [self.pm, self.ops]:
            SavedJob.objects.create(user=self.me, job=job)
        # Session + user + one query for saved jobs with their jobs and companies.
        with self.assertNumQueries(3):
            self.client.get(reverse("tracker:list"))


class BoardTests(TrackerTestCase):
    """Notion-style board: one column per status, cards in the right column."""

    def test_five_columns_in_order(self):
        SavedJob.objects.create(user=self.me, job=self.pm)
        response = self.client.get(reverse("tracker:list"))
        self.assertEqual([label for _, label, _ in response.context["columns"]],
                         ["Saved", "Applied", "Interviewing", "Offer", "Rejected"])
        html = response.content.decode()
        positions = [html.index(f'id="column-{value}"') for value in SavedJob.Status.values]
        self.assertEqual(positions, sorted(positions))

    def test_cards_are_in_their_status_column(self):
        SavedJob.objects.create(user=self.me, job=self.pm, status=SavedJob.Status.INTERVIEWING)
        SavedJob.objects.create(user=self.me, job=self.ops, status=SavedJob.Status.APPLIED)
        columns = {value: [s.job for s in items] for value, _, items in self.client.get(reverse("tracker:list")).context["columns"]}
        self.assertEqual(columns["interviewing"], [self.pm])
        self.assertEqual(columns["applied"], [self.ops])
        self.assertEqual(columns["saved"], [])

    def test_empty_column_invites_a_drop(self):
        SavedJob.objects.create(user=self.me, job=self.pm)
        self.assertContains(self.client.get(reverse("tracker:list")), '<p class="empty-column">Drop a job here</p>', count=4)

    def test_cards_are_draggable(self):
        saved = SavedJob.objects.create(user=self.me, job=self.pm)
        response = self.client.get(reverse("tracker:list"))
        self.assertContains(response, f'data-status-url="{reverse("tracker:status", args=[saved.pk])}"')
        self.assertContains(response, 'draggable="true"')


class StatusAndRemoveTests(TrackerTestCase):
    def setUp(self):
        super().setUp()
        self.mine = SavedJob.objects.create(user=self.me, job=self.pm)
        self.theirs = SavedJob.objects.create(user=self.other, job=self.ops)

    def test_change_status(self):
        response = self.client.post(reverse("tracker:status", args=[self.mine.pk]), {"status": "interviewing"})
        self.assertRedirects(response, reverse("tracker:list"))
        self.mine.refresh_from_db()
        self.assertEqual(self.mine.status, SavedJob.Status.INTERVIEWING)

    def test_drag_and_drop_gets_a_short_json_answer(self):
        response = self.client.post(reverse("tracker:status", args=[self.mine.pk]), {"status": "offer"},
                                    HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"id": self.mine.pk, "status": "offer"})
        self.mine.refresh_from_db()
        self.assertEqual(self.mine.status, SavedJob.Status.OFFER)

    def test_drag_and_drop_unknown_status_is_refused(self):
        response = self.client.post(reverse("tracker:status", args=[self.mine.pk]), {"status": "nope"},
                                    HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 400)
        self.mine.refresh_from_db()
        self.assertEqual(self.mine.status, SavedJob.Status.SAVED)

    def test_drag_and_drop_on_another_users_card_is_not_found(self):
        response = self.client.post(reverse("tracker:status", args=[self.theirs.pk]), {"status": "offer"},
                                    HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 404)
        self.theirs.refresh_from_db()
        self.assertEqual(self.theirs.status, SavedJob.Status.SAVED)

    def test_unknown_status_is_refused(self):
        self.client.post(reverse("tracker:status", args=[self.mine.pk]), {"status": "hired-on-the-spot"})
        self.mine.refresh_from_db()
        self.assertEqual(self.mine.status, SavedJob.Status.SAVED)

    def test_remove(self):
        response = self.client.post(reverse("tracker:remove", args=[self.mine.pk]))
        self.assertRedirects(response, reverse("tracker:list"))
        self.assertFalse(SavedJob.objects.filter(pk=self.mine.pk).exists())
        self.assertTrue(Job.objects.filter(pk=self.pm.pk).exists())  # the job itself stays

    def test_i_never_see_another_users_tracker(self):
        response = self.client.get(reverse("tracker:list"))
        self.assertContains(response, "Product Manager")
        self.assertNotContains(response, "Operations Lead")

    def test_i_cannot_change_another_users_status(self):
        response = self.client.post(reverse("tracker:status", args=[self.theirs.pk]), {"status": "rejected"})
        self.assertEqual(response.status_code, 404)
        self.theirs.refresh_from_db()
        self.assertEqual(self.theirs.status, SavedJob.Status.SAVED)

    def test_i_cannot_remove_another_users_saved_job(self):
        response = self.client.post(reverse("tracker:remove", args=[self.theirs.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertTrue(SavedJob.objects.filter(pk=self.theirs.pk).exists())

    def test_status_and_remove_need_a_post(self):
        self.assertEqual(self.client.get(reverse("tracker:status", args=[self.mine.pk])).status_code, 405)
        self.assertEqual(self.client.get(reverse("tracker:remove", args=[self.mine.pk])).status_code, 405)

    def test_deleting_a_job_removes_it_from_trackers(self):
        self.pm.delete()
        self.assertFalse(SavedJob.objects.filter(pk=self.mine.pk).exists())


class TrackerDesignTests(TestCase):
    """Issue #78: each column is headed by its coloured status pill; the empty tracker says what to do."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(email="pills@example.com", password="s3cure-pass-123")
        self.client.force_login(self.user)

    def test_columns_have_status_pills(self):
        company = Company.objects.create(name="Pill Co")
        job = Job.objects.create(company=company, title="Analyst", location="Remote", posted_date=date(2026, 11, 1),
                                 apply_url="https://pill.example.com/jobs/1")
        SavedJob.objects.create(user=self.user, job=job)
        html = self.client.get(reverse("tracker:list")).content.decode()
        for value, label in SavedJob.Status.choices:
            self.assertIn(f'<span class="status status-{value}">{label}</span>', html)

    def test_empty_tracker_explains_the_next_step(self):
        response = self.client.get(reverse("tracker:list"))
        self.assertContains(response, 'class="empty-card" id="empty-tracker"')
        self.assertContains(response, "you move them along as you")


class SavedJobsLabelTests(TrackerTestCase):
    """Students couldn't find their saved jobs: the menu, page and messages now all say "Saved jobs"."""

    def saved_job_queries(self, path):
        """The SQL of every query on the saved jobs table while loading `path`."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as queries:
            self.client.get(path)
        return [q["sql"] for q in queries.captured_queries if "tracker_savedjob" in q["sql"]]

    def test_menu_says_saved_jobs_not_tracker(self):
        html = self.client.get(reverse("jobs:company_list")).content.decode()
        sidebar = html.split('<nav class="float-links"', 1)[1].split("</nav>", 1)[0]  # the top menu (was a sidebar)
        tabbar = html.split('<nav class="tabbar"', 1)[1].split("</nav>", 1)[0]
        self.assertRegex(sidebar, rf'href="{reverse("tracker:list")}"[^>]*>.*?Saved jobs')
        self.assertNotIn("Tracker", sidebar + tabbar)
        # The phone tab bar is tight: it shows "Saved", and screen readers hear "Saved jobs".
        self.assertIn('aria-label="Saved jobs"', tabbar)
        self.assertIn("<span>Saved</span>", tabbar)

    def test_home_menu_says_saved_jobs(self):
        html = self.client.get(reverse("home")).content.decode()
        self.assertRegex(html, rf'href="{reverse("tracker:list")}">Saved jobs')
        self.assertNotIn(">Tracker<", html)

    def test_badge_shows_how_many_jobs_i_saved(self):
        for job in [self.pm, self.ops]:
            SavedJob.objects.create(user=self.me, job=job)
        SavedJob.objects.create(user=self.other, job=self.pm)  # someone else's doesn't count
        for name in ["jobs:company_list", "jobs:list", "tracker:list", "home"]:
            with self.subTest(page=name):
                html = self.client.get(reverse(name)).content.decode()
                self.assertIn('<span class="nav-badge"><span class="visually-hidden">: </span>2</span>', html)
        tabbar = html.split('<nav class="tabbar"', 1)[1].split("</nav>", 1)[0]
        self.assertIn('aria-label="Saved jobs: 2"', tabbar)
        self.assertIn('<span class="nav-badge" aria-hidden="true">2</span>', tabbar)

    def test_no_badge_with_nothing_saved(self):
        self.assertNotContains(self.client.get(reverse("jobs:company_list")), "nav-badge")

    def test_no_badge_and_no_saved_jobs_query_when_logged_out(self):
        SavedJob.objects.create(user=self.me, job=self.pm)
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("jobs:company_list")), "nav-badge")
        self.assertEqual(self.saved_job_queries(reverse("jobs:company_list")), [])

    def test_badge_costs_at_most_one_count_query(self):
        SavedJob.objects.create(user=self.me, job=self.pm)
        # A page that doesn't load saved jobs itself: exactly one COUNT for the badge (sidebar and tab bar share it).
        queries = self.saved_job_queries(reverse("jobs:company_list"))
        self.assertEqual(len(queries), 1)
        self.assertIn("COUNT(", queries[0].upper())
        # Pages that already load my saved jobs (Save buttons, the Saved jobs page) reuse them: no extra query.
        for name in ["jobs:list", "tracker:list", "home"]:
            with self.subTest(page=name):
                self.assertFalse(any("COUNT(" in sql.upper() for sql in self.saved_job_queries(reverse(name))))

    def test_page_title_heading_and_subtitle(self):
        response = self.client.get(reverse("tracker:list"))
        self.assertContains(response, "<title>Saved jobs · Prospect</title>")
        self.assertContains(response, "<h1>Saved jobs</h1>")
        self.assertContains(response, "Track each one from saved → applied → interviewing")
        self.assertNotContains(response, "Tracker")

    def test_save_message_links_to_saved_jobs(self):
        response = self.save(self.pm, next=reverse("jobs:list"))
        response = self.client.get(response["Location"])
        self.assertContains(
            response,
            f'Saved “Product Manager”. <a href="{reverse("tracker:list")}">View your saved jobs</a>',
        )

    def test_save_message_escapes_the_job_title(self):
        sneaky = Job.objects.create(
            company=self.pm.company, title="<script>alert(1)</script>", location="Remote",
            posted_date=date(2026, 11, 8), apply_url="https://lanternfish-labs.example.com/careers/x",
        )
        response = self.save(sneaky, next=reverse("jobs:list"))
        html = self.client.get(response["Location"]).content.decode()
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn(
            f'Saved “&lt;script&gt;alert(1)&lt;/script&gt;”. <a href="{reverse("tracker:list")}">View your saved jobs</a>',
            html,
        )

    def test_remove_message_says_saved_jobs(self):
        saved = SavedJob.objects.create(user=self.me, job=self.pm)
        response = self.client.post(reverse("tracker:remove", args=[saved.pk]), follow=True)
        self.assertContains(response, "Removed “Product Manager” from your saved jobs.")

    def test_saved_buttons_point_to_saved_jobs(self):
        SavedJob.objects.create(user=self.me, job=self.pm)
        self.assertContains(self.client.get(reverse("jobs:list")),
                            'aria-label="Saved: Product Manager. View your saved jobs"')
        self.assertContains(self.client.get(reverse("jobs:detail", args=[self.pm.pk])), "Saved · view saved jobs")

    def test_empty_page_says_how_to_save_and_links_to_jobs(self):
        response = self.client.get(reverse("tracker:list"))
        self.assertContains(response, f'On <a class="link-accent" href="{reverse("jobs:list")}">Jobs</a>, click the')
        self.assertContains(response, "<strong>Save</strong> bookmark button")
