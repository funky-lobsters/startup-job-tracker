import colorsys
import re
import zlib
from urllib.parse import urlparse

from django.core.validators import RegexValidator
from django.db import models

from .tints import TINT_LIGHTNESS, rgb_to_hex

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

    class Discovery(models.TextChoices):
        """How the company got into our database (issue #108)."""
        TEAM = "", "Added by the team"
        YC = "yc", "Y Combinator directory"
        WEB_SEARCH = "web_search", "AI web search"

    name = models.CharField(max_length=200, unique=True)
    website = models.URLField(blank=True)
    stage = models.CharField(max_length=20, choices=Stage.choices, blank=True)
    industry = models.CharField(max_length=20, choices=Industry.choices, blank=True)
    location = models.CharField(max_length=200, blank=True)
    description = models.TextField(blank=True)
    # Where `manage.py import_jobs` reads the jobs: a job board (Greenhouse, Lever, Ashby, YC), e.g.
    # https://jobs.ashbyhq.com/linear, or any other careers page, which the AI reads (jobs/page_reader.py).
    careers_url = models.URLField("careers page", max_length=500, blank=True)
    # How we found it: added by the team (CSV / admin) or by the scout (`manage.py scout_companies`, issue #108).
    discovered_via = models.CharField(max_length=20, choices=Discovery.choices, blank=True, default=Discovery.TEAM)
    yc_batch = models.CharField("YC batch", max_length=30, blank=True, help_text='e.g. "Winter 2026"; empty if not a YC company.')
    # Last time `import_jobs` tried to refresh this company's jobs (even if its board failed). Imports with a time limit
    # start with the companies that waited longest, so over a few runs every company gets its turn.
    jobs_refreshed_at = models.DateTimeField("jobs last refreshed or tried", null=True, blank=True)
    # For careers pages the AI reads (jobs/page_reader.py): a fingerprint of the page last time, so the AI only reads
    # it again when it changed.
    careers_page_fingerprint = models.CharField(max_length=64, blank=True)
    # How many reads in a row found no jobs on a careers page that had some. One empty read (a page that didn't load
    # properly) leaves the jobs alone; the second in a row closes them.
    careers_page_empty_reads = models.PositiveSmallIntegerField(default=0)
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
    # Last time `pick_brand_tints` tried this company's logo (issue #69). When the app starts, seed only tries companies
    # never tried before, so a logo that can't be read doesn't cost time on every start; the daily GitHub Action retries.
    brand_tint_tried_at = models.DateTimeField("house colour last tried", null=True, blank=True)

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
    def yc_label(self):
        """Short YC tag, e.g. "Winter 2026" -> "YC W26". Empty if not a YC company."""
        match = re.match(r"^(Winter|Spring|Summer|Fall)\s+20(\d\d)$", self.yc_batch.strip())
        if not match:
            return f"YC {self.yc_batch}".strip() if self.yc_batch else ""
        return f"YC {match.group(1)[0]}{match.group(2)}"

    @property
    def initial(self):
        """First letter of the name, shown in the tile when there is no logo."""
        return self.name[:1].upper()

    @property
    def initial_tint(self):
        """Colour of the letter tile shown when there's no usable logo (#96): the house colour, or, if the company has
        none (no logo to pick it from), a light colour made from its name, so each one gets its own and keeps it."""
        if self.brand_tint:
            return self.brand_tint
        hue = zlib.crc32(self.name.encode()) % 360 / 360
        return rgb_to_hex(c * 255 for c in colorsys.hls_to_rgb(hue, TINT_LIGHTNESS, 0.7))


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
        YC = "yc", "Y Combinator jobs"
        WEBSITE = "website", "Careers page (read by AI)"

    class RoleType(models.TextChoices):
        """The kind of job. `classify_role` in jobs/job_boards.py sorts imported jobs into these from their title.
        Profiles (profiles/models.py) use the same list, so a new role here also appears in the profile chips."""
        PRODUCT = "product", "Product"
        OPERATIONS = "operations", "Operations"
        STRATEGY = "strategy", "Strategy"
        VC_INVESTING = "vc_investing", "VC / Investing"
        FINANCE = "finance", "Finance"                            # issue #95
        GROWTH_MARKETING = "growth_marketing", "Growth / Marketing"
        SALES_BD = "sales_bd", "Sales / BD"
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


class ScoutLead(models.Model):
    """A startup the scout found (issue #108) and what it decided about it.

    Leads come from the YC directory or the AI's web search. The scout only turns a lead into a Company after our own
    code has checked that it has a job board we can read with at least one open business role. Rejected leads are
    kept (with the reason) so the same startup isn't checked again every day; they are re-checked after a while.
    """

    class Status(models.TextChoices):
        NEW = "new", "Not checked yet"
        ADDED = "added", "Added to the site"
        REJECTED = "rejected", "Not added"
        ALREADY_LISTED = "already_listed", "Already on the site"
        CHECK_BY_HAND = "check_by_hand", "Same name as a company we list: check by hand"

    domain = models.CharField(max_length=255, unique=True, help_text='The website without https:// and www., e.g. "acme.com".')
    name = models.CharField(max_length=200)
    website = models.URLField(max_length=500)
    found_via = models.CharField(max_length=20, choices=Company.Discovery.choices)
    found_because = models.CharField(max_length=500, blank=True, help_text="Why the scout picked it up (YC batch, the news it found).")
    facts = models.JSONField(default=dict, blank=True, help_text="What the source told us (YC slug, batch, industry, ...).")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW, db_index=True)
    reason = models.CharField(max_length=500, blank=True, help_text="Why it was or wasn't added.")
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.SET_NULL, related_name="scout_leads")
    found_at = models.DateTimeField(auto_now_add=True)
    checked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-found_at"]

    def __str__(self):
        return f"{self.name} ({self.get_status_display()})"
