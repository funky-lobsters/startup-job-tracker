"""Issue #149: short, clean location labels on job lists. Examples are real labels from production (Dec 10)."""

from datetime import date

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .locations import places_in, short_location
from .models import Company, Job

LONG = ("San Francisco, CA, US / Boston, MA, US / Remote (San Francisco, CA, US; Boston, MA, US; Seattle, WA, US; "
        "Washington, DC, US; New York, NY, US; Tampa, FL, US; Los Angeles, CA, US)")


class ShortLocationTests(SimpleTestCase):
    def check(self, location, expected):
        self.assertEqual(short_location(location), expected, location)

    def test_simple_labels_are_unchanged(self):
        for location in ["New York, NY", "New York City, NY", "Hyderabad", "Remote", "Remote (US)", "London, UK"]:
            self.check(location, location)

    def test_empty(self):
        self.check("", "")
        self.check(None, "")

    def test_hq_and_remote_noise_removed(self):
        self.check("New York, NY (HQ) (Remote)", "New York, NY · Remote")
        self.check("New York, NY (HQ)", "New York, NY")
        self.check("Europe (Remote)", "Europe · Remote")

    def test_same_city_written_twice_shows_once(self):
        self.check("Paris, IDF, FR / Paris, Île-de-France, FR", "Paris")
        self.check("Bengaluru, KA, IN / Bengaluru, Karnataka, IN", "Bengaluru")
        self.check("San Francisco, CA, US / Remote (San Francisco, CA, US)", "San Francisco · Remote")

    def test_one_city_and_remote(self):
        self.check("San Francisco, CA, US / Remote (US)", "San Francisco · Remote")

    def test_several_cities_become_first_city_plus_count(self):
        self.check("San Francisco, CA, New York, NY, Portland, OR, or Remote within Canada or United States",
                   "San Francisco + 2 more · Remote")
        self.check("Stockholm, Stockholm County, SE / London, England, GB / New York, NY, US", "Stockholm + 2 more")
        self.check("New York City, NY; San Francisco, CA", "New York + 1 more")
        self.check("Munich, Germany or Bordeaux, France", "Munich + 1 more")
        self.check(LONG, "San Francisco + 6 more · Remote")

    def test_bare_state_codes_are_not_counted_as_places(self):
        self.check("CA, US / Oakland, CA, US / San Francisco, CA, US / Remote (US)", "Oakland + 1 more · Remote")
        self.check("DL, IN / Delhi, IN", "Delhi")
        self.check("CA, US / TX, US / Remote (US)", "CA + 1 more · Remote")  # nothing else to show

    def test_short_codes_that_are_places_still_count(self):
        self.check("SG / San Francisco, CA, US / Remote", "San Francisco + 1 more · Remote")
        self.check("SF / NYC", "New York + 1 more")
        self.check("US / Canada", "Canada + 1 more")

    def test_hyphenated_city_names_do_not_crash(self):
        for location in ["New-York", "Washington-DC", "San-Francisco, CA", "Los-Angeles / Remote"]:
            self.assertTrue(short_location(location), location)
        self.check("New-York", "New-York")

    def test_template_filter_shows_the_text_as_written_if_anything_goes_wrong(self):
        from unittest.mock import patch

        from core.templatetags.prospect import short_location as location_filter
        with patch("core.templatetags.prospect._short_location", side_effect=ValueError):
            self.assertEqual(location_filter("Odd place"), "Odd place")

    def test_first_city_is_the_one_written_first(self):
        self.check("Paris, France; Berlin, Germany; London, UK", "Paris + 2 more")
        self.check("Tel Aviv, Israel / New York, NY", "Tel Aviv + 1 more")

    def test_long_single_place_uses_its_short_name(self):
        self.check("San Francisco Bay Area, California, United States", "San Francisco")

    def test_short_label_never_longer_than_the_original(self):
        for location in ["NYC", "SF Bay Area", "Remote - US", "Hybrid"]:
            self.assertLessEqual(len(short_location(location)), len(location), location)

    def test_filter_still_sees_every_place(self):
        # Only the display changes: the Location filter keeps reading the full text.
        self.assertEqual(set(places_in("Stockholm, Stockholm County, SE / London, England, GB / New York, NY, US")),
                         {"stockholm", "london", "new-york"})


class ShortLocationOnPagesTests(TestCase):
    def setUp(self):
        company = Company.objects.create(name="Acme", website="https://acme.test")
        self.job = Job.objects.create(company=company, title="Chief of Staff", location=LONG,
                                      posted_date=date(2026, 12, 1), apply_url="https://acme.test/jobs/1")
        Job.objects.create(company=company, title="Strategy Lead", location=LONG,
                           posted_date=date(2026, 12, 2), apply_url="https://acme.test/jobs/2")
        user = get_user_model().objects.create_user(email="labels@example.com", password="s3cure-pass-123")
        self.client.force_login(user)

    def test_jobs_list_shows_short_label_with_full_text_on_hover(self):
        html = self.client.get(reverse("jobs:list")).content.decode()
        self.assertIn(">San Francisco + 6 more · Remote</span>", html)
        self.assertIn('title="San Francisco, CA, US / Boston, MA, US / Remote', html)

    def test_job_page_keeps_the_full_list(self):
        html = self.client.get(reverse("jobs:detail", args=[self.job.pk])).content.decode()
        self.assertIn("<dd>San Francisco, CA, US / Boston, MA, US / Remote (San Francisco", html)
        self.assertIn("San Francisco + 6 more · Remote", html)  # the other job at this company, in the side list

    def test_company_page_uses_short_label(self):
        company_html = self.client.get(reverse("jobs:company_detail", args=[self.job.company.pk])).content.decode()
        self.assertIn("San Francisco + 6 more · Remote", company_html)
        self.assertNotIn("Tampa", company_html)
