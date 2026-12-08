"""The AI reads a startup's own careers page (issue #108, part 2).

Many young startups don't use Ashby, Greenhouse, Lever or YC's job board: their jobs are on their own website, a
Notion page, or a careers page built with a website builder. For those:

1. **Get the page as a person would see it.** If Playwright (a real, invisible browser) is installed, as it is in the
   daily "Refresh startups" GitHub Action, we use it, because many careers pages only show their jobs after the
   page's JavaScript runs. Otherwise a plain download. We follow the site's robots.txt either way.
2. **If the page links to a job board we can read** (Ashby, Greenhouse, Lever, YC), we use that board instead: it's
   exact and needs no AI.
3. **Otherwise the AI reads the page's text and links** (structured output: title, location, link, employment type
   for each open job). It is only called when the page has changed since last time (we keep a fingerprint), so a
   page that stays the same costs nothing.
4. **Our code checks every job the AI returns before it is saved:**
   - the job title must really appear within one line of the page's text (so the AI can't invent a job, or glue
     two menu items together); a one-word title also needs its own job link (it could be a menu item);
   - the link must be one of the links really on the page; otherwise the job links to the careers page itself;
   - the location is kept only if it's written next to the title on the page;
   - at most MAX_JOBS jobs, no duplicates.
   A single read that finds no jobs on a page that had some doesn't close them: only two in a row do (a page that
   failed to load properly once shouldn't wipe a startup's jobs).
   Jobs read this way are labelled on the job page ("Read from <company>'s careers page by our AI").

Switch it off with SCOUT_READS_CAREERS_PAGES=false (or `--no-page-reading` on the commands); then only job boards
are used. Tests replace the page download, the browser and the AI with fakes.
"""

import hashlib
import json
import re
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin, urlsplit

from django.conf import settings

from recommendations.ai import AIError, call_openrouter

from .job_boards import JobBoardError, Posting, _employment, _workplace_from_text, download

MAX_PAGE_TEXT = 24_000      # characters of page text sent to the AI (a long careers page is ~10 000)
MAX_LINKS = 300
MAX_JOBS = 40
BROWSER_TIMEOUT_MS = 25_000
SETTLE_TIMEOUT_MS = 6_000
PAGE_TIMEOUT_SECONDS = 20
MAX_PAGE_BYTES = 5_000_000

SCHEMA = {
    "name": "careers_page_jobs",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "jobs": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "The job title exactly as written on the page."},
                        "location": {"type": "string", "description": "As written on the page, or empty."},
                        "link": {"type": "string", "description": "The job's own link from the LINKS list, or empty."},
                        "employment_type": {"type": "string", "description": "Full time, Part time, Internship, "
                                                                             "Contract, or empty if not stated."},
                    },
                    "required": ["title", "location", "link", "employment_type"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["jobs"],
        "additionalProperties": False,
    },
}

SYSTEM_PROMPT = (
    "You read a company's careers page and list the open jobs on it. Use only what is on the page: copy each job "
    "title exactly as written, and for its link pick the matching URL from the LINKS list (or leave it empty). "
    "Don't list departments, perks, blog posts, or 'general application / don't see your role' entries as jobs. "
    "If the page lists no open jobs, return an empty list."
)


class PageReadError(Exception):
    """The careers page couldn't be read (blocked, empty, AI unavailable)."""


def enabled():
    return bool(settings.SCOUT_READS_CAREERS_PAGES and settings.OPENROUTER_API_KEY)


# --- 1. Getting the page ---------------------------------------------------------------------------------------

def get_page(url):
    """The page's HTML after its JavaScript ran (browser) or as downloaded. Raises PageReadError."""
    from .scout import allowed_by_robots  # robots.txt rules, shared with the scout

    if not allowed_by_robots(url):
        raise PageReadError("the site asks automated visitors not to read this page (robots.txt)")
    page = render_in_browser(url)
    if page is None:
        try:
            page = download(url, accept="text/html", timeout=PAGE_TIMEOUT_SECONDS, max_bytes=MAX_PAGE_BYTES).decode(
                "utf-8", errors="replace")
        except JobBoardError as error:
            raise PageReadError(str(error)) from error
    return page


def render_in_browser(url):
    """The page's HTML from a real (invisible) Chromium, or None if Playwright isn't installed or it failed.

    Like download(), the browser never loads anything from a private or internal address: every request the page
    makes (redirects, scripts, frames) is checked first and blocked if it isn't a public web address."""
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    from .job_boards import USER_AGENT, PrivateAddress, check_public

    public = {}

    def guard(route):
        target = route.request.url
        host = urlsplit(target).hostname or ""
        if urlsplit(target).scheme not in ("http", "https", "data", "blob"):
            return route.abort()
        if host and host not in public:
            try:
                check_public(target)
                public[host] = True
            except PrivateAddress:
                public[host] = False
        return route.continue_() if public.get(host, True) else route.abort()

    try:
        check_public(url)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                # The guard sits on the whole browser context, so pop-ups are covered too; no service workers.
                context = browser.new_context(user_agent=USER_AGENT, service_workers="block")
                context.route("**/*", guard)
                page = context.new_page()
                try:
                    response = page.goto(url, wait_until="load", timeout=BROWSER_TIMEOUT_MS)
                except PlaywrightError:
                    response = None  # slow page: use whatever it has shown so far
                    if page.url in ("", "about:blank"):
                        return None  # it never opened at all: let the plain download try
                if response is not None and response.status >= 400:
                    # an error or bot-check page is not "a careers page with no jobs"
                    raise PageReadError(f"the careers page answered with an error (HTTP {response.status})")
                try:
                    # Give the page's JavaScript a moment to fill in the job list. Pages with chat widgets or
                    # analytics never go fully quiet, so this is a short, best-effort wait.
                    page.wait_for_load_state("networkidle", timeout=SETTLE_TIMEOUT_MS)
                except PlaywrightError:
                    pass
                return page.content()
            finally:
                browser.close()
    except PrivateAddress as error:
        raise PageReadError(f"the careers page can't be read ({error})") from error
    except (PlaywrightError, OSError):
        return None


# --- 2. Text and links -----------------------------------------------------------------------------------------

class _PageParser(HTMLParser):
    SKIP = {"script", "style", "noscript", "template", "svg", "head"}
    BLOCK = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article", "br", "a", "td"}

    def __init__(self, base_url):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.parts, self.links = [], []
        self.skip_depth = 0
        self._href, self._link_text = None, []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip_depth += 1
        if tag in self.BLOCK:
            self.parts.append("\n")
        if tag == "a":
            self._href, self._link_text = dict(attrs).get("href"), []

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip_depth:
            self.skip_depth -= 1
        if tag == "a" and self._href:
            url = clean_link(urljoin(self.base_url, self._href))
            if url:
                self.links.append((url, " ".join("".join(self._link_text).split())[:150]))
            self._href = None

    def handle_data(self, data):
        if not self.skip_depth:
            self.parts.append(data)
            if self._href is not None:
                self._link_text.append(data)


def text_and_links(page_html, base_url):
    """The page's visible text (one line per block) and its links [(url, text)], without duplicates."""
    parser = _PageParser(base_url)
    parser.feed(page_html)
    lines = [" ".join(line.split()) for line in "".join(parser.parts).split("\n")]
    text = "\n".join(line for line in lines if line)
    seen, links = set(), []
    for url, label in parser.links:
        if url not in seen:
            seen.add(url)
            links.append((url, label))
    return text, links[:MAX_LINKS]


def clean_link(url):
    url, _ = urldefrag(url.strip())
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or len(url) > 500:
        return ""
    return url.rstrip("/") if parts.path not in ("", "/") else url


CHECK_VERSION = 2  # bump when the prompt or the checks change, so unchanged pages are read again


def fingerprint(text, links):
    """Changes when the page's jobs could have changed (its text or links), or the AI model or our checks change."""
    payload = json.dumps({"model": settings.OPENROUTER_MODEL, "version": CHECK_VERSION, "text": text[:MAX_PAGE_TEXT],
                          "links": links}, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


# --- 3 + 4. The AI reads it, our code checks it ----------------------------------------------------------------

def read_jobs(company_name, careers_url, text, links, today=None):
    """Postings the AI found on the page, each checked against the page itself. Raises PageReadError."""
    if len(text) < 40:
        raise PageReadError("the page has almost no text (it may need a browser to show its jobs)")
    link_lines = "\n".join(f"- {url} ({label})" if label else f"- {url}" for url, label in links)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Company: {company_name}\nCareers page: {careers_url}\n\nPAGE TEXT:\n"
                                    f"{text[:MAX_PAGE_TEXT]}\n\nLINKS:\n{link_lines}"},
    ]
    try:
        reply = call_openrouter(messages, schema=SCHEMA, timeout=90)
    except AIError as error:
        raise PageReadError(f"the AI couldn't read the page ({error})") from error
    return check_jobs(reply, careers_url, text, links, today or date.today())


def check_jobs(reply_text, careers_url, text, links, today):
    try:
        items = json.loads(reply_text)["jobs"]
        if not isinstance(items, list):
            raise TypeError("jobs is not a list")
    except (ValueError, KeyError, TypeError) as error:
        raise PageReadError("the AI's answer was not in the expected format") from error

    lines = [normalize(line) for line in text.split("\n")]
    all_titles = {normalize(item.get("title") or "") for item in items if isinstance(item, dict)} - {"  ", " "}
    page_links = {url for url, _ in links}
    careers = clean_link(careers_url)
    postings, seen, seen_links = [], set(), set()
    for item in items:
        if not isinstance(item, dict):
            continue
        title = " ".join(str(item.get("title") or "").split())[:200]
        key = normalize(title)
        # The title must appear within one line of the page (not glued together from two nav items).
        title_lines = [i for i, line in enumerate(lines) if key.strip() and key in line]
        if not title_lines:
            continue  # empty, or not on the page: the AI made it up or changed it
        link = clean_link(str(item.get("link") or ""))
        has_own_link = link in page_links and link != careers
        if len(key.split()) == 1 and not (has_own_link and JOB_LINK.search(urlsplit(link).path)):
            continue  # one word ("Partners", "Operations") could be a menu item: only with its own job link
        location = " ".join(str(item.get("location") or "").split())[:200]
        if location and not near(lines, title_lines, normalize(location), all_titles - {key}):
            location = ""  # only if it's written next to the title, not somewhere else on the page
        if (key, normalize(location)) in seen:
            continue
        seen.add((key, normalize(location)))
        if not has_own_link or link in seen_links:
            link = f"{careers_url}#{slug(title, location)}"  # no job page of its own: the careers page, one anchor per job
        seen_links.add(link)
        postings.append(Posting(
            title=title, location=location or "Not listed", apply_url=link, posted_date=today,
            employment_type=_employment(item.get("employment_type")), workplace_type=_workplace_from_text(location),
        ))
        if len(postings) == MAX_JOBS:
            break
    return postings


# A link that looks like one job's posting, not a department page: a number or an ID after /jobs/, /careers/, ...
# ("/careers/42-ops", "/jobs/3f2a9c1e-..."), not "/careers/operations".
JOB_LINK = re.compile(r"/(?:jobs?|careers?|positions?|openings?|roles?|vacanc\w*|postings?|apply)/[^/]*\d"
                      r"|/\d{3,}(?:/|$|-)|[0-9a-f]{8}-[0-9a-f]{4}-", re.I)


def near(lines, title_lines, needle, other_titles=(), after=3):
    """True if `needle` is on one of the title's lines or the few lines after it, stopping at the next job's title
    (a job's details sit right under its title, not under the next job)."""
    for i in title_lines:
        for j in range(i, min(len(lines), i + after + 1)):
            if j > i and any(title in lines[j] for title in other_titles):
                break  # the next job starts here
            if needle in lines[j]:
                return True
    return False


def read_careers_page(company_name, url, previous_fingerprint="", usable_board=None):
    """Everything above, for one careers page. Returns a dict with one of:
    {"boards": [(provider, board), ...]}            the page links to a job board we can read: use that instead
    {"unchanged": True, "fingerprint": ...}         same page as last time: keep its jobs, no AI call
    {"postings": [...], "fingerprint": ...}         the checked jobs the AI found
    `usable_board(provider, board)`: boards for which it says False (e.g. another listed company's) are ignored, and
    the page is read by the AI instead. Raises PageReadError."""
    from .scout import boards_in_html

    page = get_page(url)
    boards = [b for b in boards_in_html(page) if usable_board is None or usable_board(*b)]
    if boards:
        return {"boards": boards}
    text, links = text_and_links(page, url)
    page_print = fingerprint(text, links)
    if page_print == previous_fingerprint:
        return {"unchanged": True, "fingerprint": page_print}
    return {"postings": read_jobs(company_name, url, text, links), "fingerprint": page_print}


def normalize(text):
    """Lower-case words separated by single spaces, punctuation removed, padded: ' head of operations '."""
    return " " + " ".join(re.sub(r"[^\w]+", " ", str(text).casefold()).split()) + " "


def slug(title, location=""):
    """'Chief of Staff' -> 'chief-of-staff-1a2b3c': readable, plus a short code so two long or same titles in different
    cities never share a link."""
    code = hashlib.sha256(f"{title}|{location}".encode()).hexdigest()[:6]
    return ("-".join(normalize(title).split())[:80] or "job") + "-" + code
