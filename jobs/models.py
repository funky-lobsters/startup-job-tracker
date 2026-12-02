from urllib.parse import urlparse

from django.core.validators import RegexValidator
from django.db import models

# Google's icon service: a 128px square icon for most company websites (issue #72). The visitor's browser loads it.
# Nothing is stored on disk; the server only downloads it briefly to pick the house colour (issue #73).
FAVICON_URL = "https://www.google.com/s2/favicons?domain={domain}&sz=128"


class Company(models.Model):
    """A startup (or VC firm) that posts jobs."""

    class Stage(models.TextChoices):
        PRE_SEED = "pre_seed", "Pre-seed"
        SEED = "seed", "Seed"
        SERIES_A = "series_a", "Series A"
        SERIES_B_PLUS = "series_b_plus", "Series B+"

    class Industry(models.TextChoices):
        """What the company works on. Shown as a filter on /jobs/ and /companies/ and as a tag."""
        FINTECH = "fintech", "Fintech"
        AI_DATA = "ai_data", "AI & data"
        SOFTWARE = "software", "B2B software"
        CLIMATE = "climate", "Climate"
        HEALTH = "health", "Health"
        COMMERCE = "commerce", "Commerce"
        MOBILITY = "mobility", "Mobility & robotics"
        EDUCATION = "education", "Education"
        INVESTING = "investing", "VC & investing"
        OTHER = "other", "Other"

    name = models.CharField(max_length=200, unique=True)
    website = models.URLField(blank=True)
    stage = models.CharField(max_length=20, choices=Stage.choices, blank=True)
    industry = models.CharField(max_length=20, choices=Industry.choices, blank=True)
    location = models.CharField(max_length=200, blank=True)
    description = models.TextField(blank=True)
    # Public job board (Greenhouse, Lever or Ashby) that `manage.py import_jobs` reads, e.g. https://jobs.ashbyhq.com/linear
    careers_url = models.URLField("careers page", max_length=500, blank=True)
    # Web address of a square logo image (issue #72). Leave empty to use the website's icon from Google.
    # We store the address, not the file: the course doesn't allow uploads on the server's disk.
    logo_url = models.URLField(
        "logo address", max_length=500, blank=True,
        help_text="Web address of a square logo image. Leave empty to use the icon of the company's website.",
    )

    # The company's light "house colour" (issue #73), e.g. #F1F7C9. `manage.py pick_brand_tints` fills it from the logo;
    # the team can also type one in the admin (it's never overwritten). Empty means the neutral grey #F4F6F9.
    brand_tint = models.CharField(
        "house colour", max_length=7, blank=True,
        validators=[RegexValidator(r"^#[0-9A-Fa-f]{6}$", "Use a hex colour like #F1F7C9.")],
        help_text="Very light colour from the logo, like #F1F7C9. Leave empty to pick it automatically from the logo.",
    )

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "companies"

    def __str__(self):
        return self.name

    @property
    def domain(self):
        """The website without https:// and www., e.g. "ramp.com". Empty if there's no website."""
        host = (urlparse(self.website).hostname or "") if self.website else ""
        return host.removeprefix("www.")

    @property
    def logo_src(self):
        """Where the logo image comes from: the logo address if set, else the website's icon. Empty if neither."""
        if self.logo_url:
            return self.logo_url
        if self.domain and not self.domain.endswith((".example.com", ".example", ".test")):  # demo data: letter only
            return FAVICON_URL.format(domain=self.domain)
        return ""

    @property
    def tint(self):
        """The house colour to paint behind the logo: the stored one, or the neutral grey."""
        return self.brand_tint or "#F4F6F9"

    @property
    def initial(self):
        """First letter of the name, shown in the tile when there is no logo."""
        return self.name[:1].upper()


class JobQuerySet(models.QuerySet):
    def open(self):
        """Jobs still listed by the company. Imported jobs that disappear from the careers page are closed."""
        return self.filter(is_open=True)


class Job(models.Model):
    """One role at a company. `apply_url` points to the original posting."""

    class Source(models.TextChoices):
        MANUAL = "", "Added by hand / demo data"
        GREENHOUSE = "greenhouse", "Greenhouse"
        LEVER = "lever", "Lever"
        ASHBY = "ashby", "Ashby"

    class RoleType(models.TextChoices):
        PRODUCT = "product", "Product"
        OPERATIONS = "operations", "Operations"
        STRATEGY = "strategy", "Strategy"
        VC_INVESTING = "vc_investing", "VC / Investing"
        OTHER = "other", "Other"

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="jobs")
    title = models.CharField(max_length=200)
    location = models.CharField(max_length=200)
    role_type = models.CharField(max_length=20, choices=RoleType.choices, default=RoleType.OTHER)
    posted_date = models.DateField()
    apply_url = models.URLField(max_length=500)
    # Set by `manage.py import_jobs` (issue #34). Imported jobs are matched by apply_url, so a company can list
    # the same title twice (e.g. one per city); that's why there is no longer a unique (company, title) rule.
    source = models.CharField(max_length=20, choices=Source.choices, blank=True, default=Source.MANUAL)
    is_open = models.BooleanField(default=True, db_index=True)
    last_seen_at = models.DateTimeField(null=True, blank=True, help_text="Last time the import saw it on the careers page.")

    # Details from the job board ("At a glance" job page). Blank for demo / hand-made jobs.
    description = models.TextField(blank=True, help_text="Safe HTML (see jobs/html_clean.py): paragraphs, headings, lists.")
    department = models.CharField(max_length=200, blank=True)
    employment_type = models.CharField(max_length=50, blank=True)   # "Full time", "Internship", …
    workplace_type = models.CharField(max_length=30, blank=True)    # "Remote", "Hybrid", "On-site"
    compensation = models.CharField(max_length=300, blank=True)     # as the company writes it, e.g. "$160K – $190K • Offers Equity"

    # The AI's "At a glance" summary of the description (jobs/glance.py), and a fingerprint of the text it was made
    # from: when the description changes, the fingerprint no longer matches and a new summary is made.
    glance = models.JSONField(null=True, blank=True)
    glance_fingerprint = models.CharField(max_length=64, blank=True)
    glance_at = models.DateTimeField(null=True, blank=True)

    objects = JobQuerySet.as_manager()

    class Meta:
        ordering = ["-posted_date", "-id"]  # newest first

    def __str__(self):
        return f"{self.title} at {self.company}"
