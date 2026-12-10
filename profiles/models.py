from django.conf import settings
from django.db import models

from jobs.models import Job

# Same keys as the job filters (issue #26), so recommendations (#32) can compare a profile with jobs. Taken straight
# from the job's role list, so a role added there (e.g. Finance, issue #95) is also a profile chip.
ROLE_TYPE_CHOICES = list(Job.RoleType.choices)
STAGE_CHOICES = [
    ("pre_seed", "Pre-seed"),
    ("seed", "Seed"),
    ("series_a", "Series A"),
    ("series_b_plus", "Series B+"),
]


class Profile(models.Model):
    """A job seeker's background and preferences. One per user; the AI recommendations (#32) read it."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    background = models.TextField(blank=True, help_text="Your education and work experience, in a few sentences.")
    skills = models.TextField(blank=True, help_text="For example: financial modeling, SQL, customer research.")
    preferred_role_types = models.JSONField(default=list, blank=True)  # list of ROLE_TYPE_CHOICES keys
    preferred_locations = models.CharField(
        max_length=300, blank=True, help_text="Comma-separated, for example: New York, Boston, Remote."
    )
    preferred_stages = models.JSONField(default=list, blank=True)  # list of STAGE_CHOICES keys
    updated_at = models.DateTimeField(auto_now=True)

    # AI-personalised board (Bemnet, Dec 2): the person says what they want in a sentence or two ("about"); the AI turns
    # it into the preferences above plus industries and keywords (profiles/understand.py). They can then remove or add
    # chips by hand. The Jobs page ranks jobs against these (jobs/matching.py).
    about = models.TextField(blank=True, max_length=1000)
    preferred_industries = models.JSONField(default=list, blank=True)  # list of Company.Industry keys
    keywords = models.JSONField(default=list, blank=True)              # short phrases, e.g. "equity", "B2B", "first PM"
    understood_at = models.DateTimeField(null=True, blank=True)        # when the AI last read `about`

    def __str__(self):
        return f"Profile of {self.user}"

    def role_type_labels(self):
        labels = dict(ROLE_TYPE_CHOICES)
        return [labels[key] for key in self.preferred_role_types if key in labels]

    def industry_labels(self):
        from jobs.models import Company

        labels = dict(Company.Industry.choices)
        return [labels[key] for key in self.preferred_industries if key in labels]

    def location_list(self):
        return [part.strip() for part in self.preferred_locations.split(",") if part.strip()]

    @property
    def is_personalised(self):
        """True once there is anything to match jobs against."""
        return bool(self.preferred_role_types or self.preferred_industries or self.preferred_stages
                    or self.location_list() or self.keywords)

    @property
    def has_search(self):
        """True once the person told us what they're looking for (a sentence) or picked any chip. Until then, Home and
        Jobs show a small banner inviting them to (issue #131)."""
        return bool(self.about.strip() or self.is_personalised)

    def stage_labels(self):
        labels = dict(STAGE_CHOICES)
        return [labels[key] for key in self.preferred_stages if key in labels]
