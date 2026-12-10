"""The startup scout (issue #108): find young startups that are hiring business roles, check them, add them.

No hand-made list. Every run:

1. **Find leads** (`find_yc_leads`, `find_news_leads`):
   - YC's public directory of companies that say they are hiring (the yc-oss open data mirror of ycombinator.com),
     recent batches first;
   - the AI's web search for startups that just raised a pre-seed, seed or Series A round (jobs/scout_ai.py).
   Each lead is saved once (by website domain), so the same startup is never checked twice in a row.

2. **Check each new lead** (`check_lead`), our own code, no guessing:
   - find its job board: links to Ashby / Greenhouse / Lever on its website or careers page, the careers page the AI
     suggested, or its YC jobs page; if it has none, the AI reads its own careers page (jobs/page_reader.py, every job
     checked against the page);
   - download the jobs and keep the startup **only if at least one open role fits our users** (product, strategy,
     operations, VC, other business roles). Engineering-only startups are not added.
   - for the ones we keep, the AI looks up stage, industry, location and a one-line description (web search);
     if the AI is not set up or fails, we use what YC says.

3. **Add** the company (with `discovered_via`) and import its jobs with the normal importer.

Rejected leads keep their reason (visible in the admin under "Scout leads") and are checked again after
RECHECK_AFTER_DAYS, since startups start hiring all the time.

Only `jobs.job_boards.download` and the AI calls use the network; tests replace both with fakes.
"""

import json
import re
from dataclasses import dataclass, field
from datetime import timedelta
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from django.db import transaction
from django.utils import timezone

from recommendations.ai import AIError

from . import page_reader, scout_ai
from .job_boards import (USER_AGENT, JobBoardError, RateLimited, careers_url_for, classify_role, download,
                         fetch_jobs, parse_careers_url)
from .models import Company, Job, ScoutLead

YC_DIRECTORY_URL = "https://yc-oss.github.io/api/companies/hiring.json"
RECHECK_AFTER_DAYS = 14
PAGE_TIMEOUT_SECONDS = 15
MAX_PAGE_BYTES = 3_000_000
MAX_CAREERS_LINKS = 3

# YC's industry -> ours, used when the AI can't look the company up.
YC_INDUSTRIES = {
    "Fintech": Company.Industry.FINTECH,
    "Healthcare": Company.Industry.HEALTH,
    "Education": Company.Industry.EDUCATION,
    "Consumer": Company.Industry.COMMERCE,
    "B2B": Company.Industry.SOFTWARE,
    "Industrials": Company.Industry.OTHER,
    "Real Estate and Construction": Company.Industry.OTHER,
    "Government": Company.Industry.OTHER,
}

# Links to job boards we can read, as they appear in a website's HTML (careers links, embedded job widgets).
BOARD_LINKS = [
    (Job.Source.ASHBY, re.compile(r"(?:jobs\.ashbyhq\.com|api\.ashbyhq\.com/posting-api/job-board)/([A-Za-z0-9][A-Za-z0-9._%-]*)")),
    (Job.Source.GREENHOUSE, re.compile(r"(?:job-boards|boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board(?:/js)?\?for=)?([A-Za-z0-9][A-Za-z0-9._-]*)")),
    (Job.Source.GREENHOUSE, re.compile(r"boards-api\.greenhouse\.io/v1/boards/([A-Za-z0-9][A-Za-z0-9._-]*)")),
    (Job.Source.LEVER, re.compile(r"jobs\.lever\.co/([A-Za-z0-9][A-Za-z0-9._-]*)")),
]
NOT_BOARDS = {"embed", "js", "api", "v1", "job_board", "jobs", "careers"}
CAREERS_WORDS = re.compile(r"\b(careers?|jobs?|join(?:[- ]us)?|hiring|open (?:roles|positions)|work with us)\b", re.I)


@dataclass
class Check:
    """What checking one lead found."""
    added: bool
    reason: str
    company: Company = None
    counts: dict = field(default_factory=dict)


# --- 1. Finding leads ------------------------------------------------------------------------------------------

def find_yc_leads(min_year, limit=None):
    """Save YC companies that say they're hiring (batch year >= min_year) as leads. Returns how many were new."""
    try:
        directory = json.loads(download(YC_DIRECTORY_URL, timeout=60, max_bytes=50_000_000))
    except (JobBoardError, ValueError) as error:
        raise JobBoardError(f"could not read the YC directory ({error})") from error
    return save_leads(parse_yc_directory(directory, min_year)[:limit])


def parse_yc_directory(directory, min_year):
    """Lead dicts for active, hiring YC companies from min_year on, newest batch first."""
    if not isinstance(directory, list):
        raise JobBoardError("the YC directory did not have the expected format")
    leads = []
    for item in directory:
        if not isinstance(item, dict) or item.get("status") not in ("Active", None) or item.get("isHiring") is False:
            continue
        year = batch_year(item.get("batch"))
        website = scout_ai.clean_website(item.get("website"))
        slug = str(item.get("slug") or "")
        if year is None or year < min_year or not website or not re.match(r"^[a-z0-9][a-z0-9-]*$", slug):
            continue
        leads.append({
            "name": " ".join(str(item.get("name") or "").split())[:200],
            "website": website,
            "found_via": Company.Discovery.YC,
            "found_because": f"YC {item.get('batch')}, hiring",
            "facts": {
                "yc_slug": slug,
                "batch": str(item.get("batch") or ""),
                "one_liner": str(item.get("one_liner") or "")[:300],
                "location": str(item.get("all_locations") or "").split(";")[0].strip()[:200],
                "industry": str(item.get("industry") or ""),
                "yc_stage": str(item.get("stage") or ""),
                "team_size": item.get("team_size") if isinstance(item.get("team_size"), int) else None,
                "logo_url": scout_ai.clean_website(item.get("small_logo_thumb_url"), keep_path=True),
                "launched_at": item.get("launched_at") if isinstance(item.get("launched_at"), int) else 0,
            },
            "_order": (year, SEASONS.get(str(item.get("batch") or "").split(" ")[0], 0)),
        })
    leads.sort(key=lambda lead: lead.pop("_order"), reverse=True)
    return [lead for lead in leads if lead["name"]]


SEASONS = {"Winter": 1, "Spring": 2, "Summer": 3, "Fall": 4}


def batch_year(batch):
    match = re.search(r"(20\d\d)", str(batch or ""))
    return int(match.group(1)) if match else None


def find_news_leads(topics):
    """Ask the AI's web search for newly funded startups in each topic; save them as leads. Returns (new, problems)."""
    new, problems = 0, []
    for topic in topics:
        try:
            found = scout_ai.find_startups(topic)
        except AIError as error:
            problems.append(f"Web search for {topic} startups failed ({error}).")
            continue
        new += save_leads([{
            "name": item["name"], "website": item["website"], "found_via": Company.Discovery.WEB_SEARCH,
            "found_because": f"News ({topic}): {item['news']}"[:500], "facts": {"news": item["news"]},
        } for item in found])
    return new, problems


def save_leads(leads):
    """Save leads we haven't seen before (same domain = same startup). Returns how many were new."""
    new = 0
    for lead in leads:
        domain = scout_ai.domain_of(lead["website"])
        if not domain or ScoutLead.objects.filter(domain=domain).exists():
            continue
        ScoutLead.objects.create(domain=domain, name=lead["name"], website=lead["website"], found_via=lead["found_via"],
                                 found_because=lead.get("found_because", "")[:500], facts=lead.get("facts", {}))
        new += 1
    return new


def leads_to_check(limit):
    """New leads first: news first (a funding round is only news for a few weeks), then YC's newest batches; then
    rejected ones due for another look."""
    due = timezone.now() - timedelta(days=RECHECK_AFTER_DAYS)
    new = ScoutLead.objects.filter(status=ScoutLead.Status.NEW)
    fresh = list(new.filter(found_via=Company.Discovery.WEB_SEARCH).order_by("found_at", "id")[:limit])
    fresh += list(new.exclude(found_via=Company.Discovery.WEB_SEARCH).order_by("found_at", "id")[:limit - len(fresh)])
    if len(fresh) < limit:
        fresh += list(ScoutLead.objects.filter(status=ScoutLead.Status.REJECTED, checked_at__lt=due)
                      .order_by("checked_at")[:limit - len(fresh)])
    return fresh


# --- 2. Checking one lead ----------------------------------------------------------------------------------------

def check_lead(lead, use_ai=True, all_roles=False, read_pages=True):
    """Decide about one lead and save the decision (and the company, if added). Returns a Check."""
    existing = existing_company(lead)
    if existing:
        return finish(lead, Check(False, f"already on the site as {existing.name}", company=existing),
                      status=ScoutLead.Status.ALREADY_LISTED)
    namesake = same_name_elsewhere(lead)
    if namesake:
        return finish(lead, Check(False, f"same name as {namesake.name} ({namesake.domain}) but another website: "
                                         "possibly the same startup, so not added automatically. Check by hand in the "
                                         "admin.", company=namesake), status=ScoutLead.Status.CHECK_BY_HAND)

    profile, ai_note = {}, ""
    boards = boards_on_website(lead.website)
    if not boards and lead.found_via != Company.Discovery.YC and use_ai:
        # Not a YC company and no job board on its website: ask the AI where its careers page is.
        profile, ai_note = ai_profile(lead)
        careers = profile.get("careers_url")
        if careers:
            boards = [parse_careers_url(careers)] if parse_careers_url(careers) else boards_on_page(careers)
    if lead.facts.get("yc_slug"):
        boards.append((Job.Source.YC, lead.facts["yc_slug"]))

    tried = []
    for provider, board in dedupe(boards):
        owner = board_owner(provider, board)
        if owner:
            # e.g. the AI guessed a board name from the startup's name and hit another company's board
            tried.append(f"{Job.Source(provider).label} board {board!r} already belongs to {owner.name}, which we list")
            continue
        try:
            postings = fetch_jobs(provider, board)
        except RateLimited:
            raise  # not the startup's fault: run() leaves it for the next run
        except JobBoardError as error:
            tried.append(f"{Job.Source(provider).label} board {board!r} couldn't be read ({error})")
            continue
        business = [p for p in postings if not p.technical and classify_role(p.title, p.department) is not None]
        if not postings:
            tried.append(f"{Job.Source(provider).label} board {board!r} has no open jobs")
            continue
        if not business and not all_roles:
            tried.append(f"{Job.Source(provider).label} board {board!r} has {len(postings)} open jobs, "
                         "none of them business roles")
            continue
        if not profile and use_ai:
            profile, ai_note = ai_profile(lead)
        return add(lead, profile, ai_note, careers_url_for(provider, board), provider, postings, all_roles)

    # No job board we can read: let the AI read the startup's own careers page (jobs/page_reader.py).
    if not boards and read_pages and use_ai and page_reader.enabled():
        if not profile:
            profile, ai_note = ai_profile(lead)
        for page_url in careers_pages(lead.website, profile.get("careers_url"), lead.name):
            owner = page_owner(page_url)
            if owner:
                tried.append(f"careers page {page_url} already belongs to {owner.name}, which we list")
                continue
            try:
                result = page_reader.read_careers_page(lead.name, page_url,
                                                       usable_board=lambda p, b: board_owner(p, b) is None)
            except page_reader.PageReadError as error:
                tried.append(f"careers page {page_url} couldn't be read ({error})")
                continue
            if result.get("boards"):  # the page (after its JavaScript ran) embeds a job board after all
                for provider, board in result["boards"]:
                    owner = board_owner(provider, board)
                    if owner:
                        tried.append(f"{Job.Source(provider).label} board {board!r} already belongs to {owner.name}, "
                                     "which we list")
                        continue
                    try:
                        postings = fetch_jobs(provider, board)
                    except RateLimited:
                        raise  # not the startup's fault: run() leaves it for the next run
                    except JobBoardError:
                        continue
                    if any(not p.technical and classify_role(p.title, p.department) for p in postings) or all_roles:
                        return add(lead, profile, ai_note, careers_url_for(provider, board), provider, postings, all_roles)
                continue
            postings = result.get("postings") or []
            business = [p for p in postings if classify_role(p.title, p.department) is not None]
            if business or (postings and all_roles):
                return add(lead, profile, ai_note, page_url, Job.Source.WEBSITE, postings, all_roles,
                           page_fingerprint=result.get("fingerprint", ""))
            tried.append(f"careers page {page_url} lists {len(postings)} open jobs, none of them business roles"
                         if postings else f"careers page {page_url} lists no open jobs")

    if not tried:
        reason = ("no job board we can read on its website yet (Ashby, Greenhouse, Lever or YC)"
                  if lead.found_via != Company.Discovery.YC else "no job board found")
    else:
        reason = "; ".join(tried)
    return finish(lead, Check(False, reason), status=ScoutLead.Status.REJECTED)


def finish(lead, check, status):
    lead.status = status
    lead.reason = check.reason[:500]
    lead.company = check.company
    lead.checked_at = timezone.now()
    lead.save()
    return check


def existing_company(lead):
    """A company we already list with the same website domain, or the same name if we don't know its website."""
    for company in Company.objects.exclude(website=""):
        if company.domain and company.domain == lead.domain:
            return company
    return Company.objects.filter(name__iexact=lead.name, website="").first()


def same_name_elsewhere(lead):
    """A listed company with the same name but another website: maybe a different startup ("Atlas"), maybe the same
    one under a second domain (acme.ai and acme.com). We can't tell, and listing one startup twice would show its jobs
    twice, so the scout leaves it for the team to decide (admin -> Scout leads)."""
    return Company.objects.filter(name__iexact=lead.name).exclude(website="").first()


def board_owner(provider, board):
    """The company we already list that uses this job board, if any (board names are case-insensitive)."""
    wanted = (provider, board.lower())
    for company in Company.objects.exclude(careers_url=""):
        found = parse_careers_url(company.careers_url)
        if found and (found[0], found[1].lower()) == wanted:
            return company
    return None


def ai_profile(lead):
    """The AI's look-up for a lead, or ({}, note) if the AI isn't set up or failed."""
    known = "; ".join(f"{k}: {v}" for k, v in lead.facts.items()
                      if k in ("batch", "one_liner", "location", "industry", "news") and v)
    try:
        return scout_ai.look_up_company(lead.name, lead.website, known), ""
    except AIError as error:
        return {}, f"AI look-up skipped ({error})"


def add(lead, profile, ai_note, careers_url, provider, postings, all_roles, page_fingerprint=""):
    """Save the company and its jobs (one transaction; the downloads happened before) and the lead's decision."""
    from .management.commands.import_jobs import Command as ImportJobs  # the normal importer
    with transaction.atomic():
        company = add_company(lead, careers_url, profile, page_fingerprint)
        counts = ImportJobs().import_company(company, provider, postings, all_roles)
        reason = f"{counts['created']} business roles on {Job.Source(provider).label}" + (f"; {ai_note}" if ai_note else "")
        return finish(lead, Check(True, reason, company=company, counts=counts), status=ScoutLead.Status.ADDED)


def careers_pages(website, ai_suggestion="", name=""):
    """Pages to read for a startup without a job board: its careers links, then the AI's suggestion, at most 2.

    The AI's suggestion must be on the startup's own site, or on a site startups use for careers pages with the
    startup's name in the address (wellfound.com/company/nova/jobs, nova.notion.site/...): never a page of some other
    company on a shared site, or the careers page of the careers-site company itself."""
    pages = careers_links(website)
    suggestion = scout_ai.clean_website(ai_suggestion, keep_path=True) if ai_suggestion else ""
    if suggestion and suggestion not in pages and not parse_careers_url(suggestion):
        host = scout_ai.domain_of(suggestion)
        if same_site(host, scout_ai.domain_of(website)):
            pages.append(suggestion)
        elif any(same_site(host, h) for h in CAREERS_PAGE_HOSTS) and names_startup(suggestion, website, name):
            pages.append(suggestion)
    return pages[:2]


GENERIC_WORDS = {"app", "www", "jobs", "job", "apply", "careers", "career", "join", "team", "hiring", "get", "try",
                 "hello", "use", "go", "the", "company", "work", "boards", "hq"}


def names_startup(url, website, name):
    """True if the part of the address that belongs to the startup (the sub-domain on the careers site, or the path)
    contains the startup's name or its domain's name, e.g. nova.notion.site or wellfound.com/company/nova."""
    keys = {scout_ai.domain_of(website).removeprefix("app.").split(".")[0], re.sub(r"[^a-z0-9]", "", name.lower()),
            "-".join(re.findall(r"[a-z0-9]+", name.lower()))} - GENERIC_WORDS
    parts = urlsplit(url.lower())
    host = (parts.hostname or "").removeprefix("www.")
    shared = next((h for h in CAREERS_PAGE_HOSTS if same_site(host, h)), "")
    own = host[: -len(shared)].rstrip(".") if shared else host  # "nova" from nova.notion.site, "" from app.dover.com
    chunks = re.findall(r"[a-z0-9-]+", own + " " + parts.path)
    words = (set(chunks) | {c.replace("-", "") for c in chunks}) - GENERIC_WORDS
    return any(len(key) >= 3 and key in words for key in keys)


def page_owner(url):
    """The company we list whose careers page this is (ignoring http/https, www and a trailing slash)."""
    def key(address):
        parts = urlsplit(address.strip())
        return ((parts.hostname or "").removeprefix("www.") + parts.path.rstrip("/")).lower()
    wanted = key(url)
    for company in Company.objects.exclude(careers_url=""):
        if key(company.careers_url) == wanted:
            return company
    return None


# Sites startups often use for a careers page that isn't a job board we read directly (with the startup's name in
# the address). Not the careers-tool companies' own websites (gem.com/careers is Gem's own jobs).
CAREERS_PAGE_HOSTS = ("notion.site", "notion.so", "wellfound.com", "apply.workable.com", "breezy.hr",
                      "recruitee.com", "teamtailor.com", "rippling-ats.com", "bamboohr.com", "pinpointhq.com",
                      "app.dover.com", "jobs.gem.com", "homerun.co", "welcometothejungle.com", "polymer.co",
                      "jobs.gusto.com")


def add_company(lead, careers_url, profile, page_fingerprint=""):
    facts = lead.facts
    stage = profile.get("stage") or yc_stage_guess(facts)
    industry = profile.get("industry") or YC_INDUSTRIES.get(facts.get("industry"), "")
    company = Company.objects.create(
        name=unique_name(lead.name),
        website=lead.website,
        careers_url=careers_url,
        careers_page_fingerprint=page_fingerprint,
        stage=stage,
        industry=industry,
        location=(profile.get("location") or facts.get("location") or "")[:200],
        description=profile.get("description") or facts.get("one_liner") or "",
        discovered_via=lead.found_via,
        yc_batch=facts.get("batch", "")[:30],
        logo_url=facts.get("logo_url") or "",
    )
    return company


def yc_stage_guess(facts):
    """Without the AI: a YC company from the last two years that YC calls 'Early' is almost always at seed; one YC
    calls 'Growth' has raised past its seed and Series A. Otherwise we don't guess."""
    year = batch_year(facts.get("batch"))
    if facts.get("yc_stage") == "Growth":
        return Company.Stage.SERIES_B_PLUS
    if year and facts.get("yc_stage") == "Early" and year >= timezone.now().year - 2:
        return Company.Stage.SEED
    return ""


def unique_name(name):
    """Company names must be unique. Same-named startups are normally left for the team (same_name_elsewhere), so
    this is only a safety net, e.g. when two leads with the same name are added in one run; it adds a number."""
    candidate, number = name, 2
    while Company.objects.filter(name__iexact=candidate).exists():
        candidate, number = f"{name} ({number})", number + 1
    return candidate[:200]


def dedupe(boards):
    seen, result = set(), []
    for board in boards:
        if board and (board[0], board[1].lower()) not in seen:
            seen.add((board[0], board[1].lower()))
            result.append(board)
    return result


# --- Finding a job board on a website -----------------------------------------------------------------------------

def boards_on_website(website):
    """Job boards we can read that the website links to, from its home page or its careers page."""
    boards = boards_on_page(website)
    if boards:
        return boards
    for link in careers_links(website):
        boards = boards_on_page(link)
        if boards:
            return boards
    return []


def boards_on_page(url):
    """Ashby / Greenhouse / Lever boards linked from one page (or the page itself if it is one)."""
    direct = parse_careers_url(url)
    if direct:
        return [direct]
    return boards_in_html(read_page(url))


def boards_in_html(page):
    """Ashby / Greenhouse / Lever boards that a page's HTML links to or embeds."""
    found = []
    for provider, pattern in BOARD_LINKS:
        for board in pattern.findall(page):
            board = board.split("%")[0].rstrip(".")
            if board.lower() not in NOT_BOARDS:
                found.append((provider, board))
    return dedupe(found)


_page_cache = {}


def careers_links(website):
    """Links on the home page that look like the careers page ("Careers", "Jobs", "Join us"), same site only."""
    page = _page_cache.get(website) or read_page(website)
    parser = _Links()
    parser.feed(page)
    home = scout_ai.domain_of(website)
    links = []
    for href, text in parser.links:
        url = urljoin(website + "/", href)
        if same_site(scout_ai.domain_of(url), home) and (CAREERS_WORDS.search(text) or CAREERS_WORDS.search(urlsplit(url).path.replace("-", " "))):
            if url not in links and scout_ai.clean_website(url, keep_path=True):
                links.append(url)
    return links[:MAX_CAREERS_LINKS]


def same_site(host, domain):
    """acme.com and jobs.acme.com are the same site as acme.com; notacme.com is not."""
    return bool(domain) and (host == domain or host.endswith("." + domain))


def read_page(url):
    """A web page's HTML as text ('' if it can't be read or the site asks robots not to)."""
    if url in _page_cache:
        return _page_cache[url]
    text = ""
    if allowed_by_robots(url):
        try:
            text = download(url, accept="text/html", timeout=PAGE_TIMEOUT_SECONDS, max_bytes=MAX_PAGE_BYTES).decode(
                "utf-8", errors="replace")
        except JobBoardError:
            text = ""
    _page_cache[url] = text
    return text


_robots_cache = {}


def allowed_by_robots(url):
    """Respect the site's robots.txt (the rules sites publish for automated visitors)."""
    parts = urlsplit(url)
    root = f"{parts.scheme}://{parts.netloc}"
    if root not in _robots_cache:
        rules = RobotFileParser()
        try:
            rules.parse(download(root + "/robots.txt", accept="text/plain", timeout=10, max_bytes=500_000)
                        .decode("utf-8", errors="replace").splitlines())
        except JobBoardError as error:
            status = getattr(error, "status", None)
            if status in (401, 403) or (status or 0) >= 500:
                rules.disallow_all = True  # refuses automated visitors, or its rules can't be read right now
            else:
                rules.parse([])  # no robots.txt (or it couldn't be read): everything is allowed
        _robots_cache[root] = rules
    return _robots_cache[root].can_fetch(USER_AGENT, url)


def reset_caches():
    _page_cache.clear()
    _robots_cache.clear()


class _Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self._href, self._text = [], None, []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href:
            self.links.append((self._href, " ".join("".join(self._text).split())))
            self._href = None


# --- 3. One run ------------------------------------------------------------------------------------------------

def run(*, sources, limit, min_year, topics, use_ai, all_roles=False, read_pages=True, log=print):
    """Find leads, check up to `limit` of them, add the good ones. Returns a summary dict."""
    reset_caches()
    summary = {"new_leads": 0, "checked": 0, "added": 0, "rejected": 0, "already_listed": 0, "check_by_hand": 0,
               "jobs": 0, "problems": []}
    if "yc" in sources:
        try:
            summary["new_leads"] += find_yc_leads(min_year)
        except JobBoardError as error:
            summary["problems"].append(str(error))
    if "news" in sources:
        if use_ai:
            new, problems = find_news_leads(topics)
            summary["new_leads"] += new
            summary["problems"] += problems
        else:
            summary["problems"].append("News search skipped: it needs the AI (OPENROUTER_API_KEY).")

    for lead in leads_to_check(limit):
        try:
            check = check_lead(lead, use_ai=use_ai, all_roles=all_roles, read_pages=read_pages)
        except RateLimited as error:
            # The lead stays as it was (checked again next run). Stop here instead of asking again and again.
            summary["problems"].append(f"Stopped early: {error}. The remaining startups are checked on the next run.")
            break
        except Exception as error:  # one odd startup never stops the run
            summary["problems"].append(f"{lead.name}: unexpected problem ({type(error).__name__}: {error})")
            ScoutLead.objects.filter(pk=lead.pk).update(status=ScoutLead.Status.REJECTED, checked_at=timezone.now(),
                                                        reason=f"unexpected problem ({type(error).__name__})")
            summary["checked"] += 1
            continue
        summary["checked"] += 1
        if check.added:
            summary["added"] += 1
            summary["jobs"] += check.counts.get("created", 0)
            log(f"+ {check.company.name}: added ({check.reason})")
        elif lead.status == ScoutLead.Status.CHECK_BY_HAND:
            summary["check_by_hand"] += 1
            log(f"? {lead.name}: {check.reason}")
        elif lead.status == ScoutLead.Status.ALREADY_LISTED:
            summary["already_listed"] += 1
        else:
            summary["rejected"] += 1
            log(f"- {lead.name}: not added ({check.reason})")
    return summary
