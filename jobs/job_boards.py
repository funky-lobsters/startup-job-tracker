"""Read open jobs from the public job boards startups use: Greenhouse, Lever, Ashby (issue #34) and YC (issue #108).

Greenhouse, Lever and Ashby publish a free, public JSON feed of a company's open jobs (the same data their careers
page shows). YC's job board (ycombinator.com/companies/<slug>/jobs, where many young YC startups post their only
listings) puts the same kind of data as JSON inside the page, so we read that instead of scraping text. A company's
board is found from its careers page address, for example:

    https://job-boards.greenhouse.io/faire              ->  Greenhouse board "faire"
    https://jobs.lever.co/outreach                      ->  Lever board "outreach"
    https://jobs.ashbyhq.com/linear                     ->  Ashby board "linear"
    https://www.ycombinator.com/companies/acme/jobs     ->  YC board "acme"

`download()` is the only function that uses the network. Everything else works on already-downloaded data, so the
tests use saved sample files and never call real websites.
"""

import html
import ipaddress
import json
import re
import socket
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .html_clean import clean_html
from .models import Job

TIMEOUT_SECONDS = 20
MAX_RESPONSE_BYTES = 25_000_000  # with descriptions a very large board is ~15 MB; refuse anything bigger

# Careers page host -> provider. The board name is the first part of the path.
HOSTS = {
    "boards.greenhouse.io": Job.Source.GREENHOUSE,
    "job-boards.greenhouse.io": Job.Source.GREENHOUSE,
    "jobs.lever.co": Job.Source.LEVER,
    "jobs.ashbyhq.com": Job.Source.ASHBY,
    "www.ycombinator.com": Job.Source.YC,
    "ycombinator.com": Job.Source.YC,
}
FEED_URLS = {
    # content=true / includeCompensation=true: also send each job's description (and Ashby's pay range).
    Job.Source.GREENHOUSE: "https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true",
    Job.Source.LEVER: "https://api.lever.co/v0/postings/{board}?mode=json",
    Job.Source.ASHBY: "https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true",
    Job.Source.YC: "https://www.ycombinator.com/companies/{board}/jobs",
}
YC_SITE = "https://www.ycombinator.com"
# YC role codes for jobs our users don't look for (engineering, design, science). Their titles are often plain
# ("Founding Member of Technical Staff"), so YC's own label is more reliable than our title keywords.
YC_TECHNICAL_ROLES = {"eng", "design", "science"}
MAX_YC_DESCRIPTIONS = 20  # each description is one more page download; only business roles need one
USER_AGENT = "funky-lobsters-job-import/1.0 (student project; startup job board for Yale MBA students)"
# Sites we visit many pages of in one run: wait this long between two requests to them, so we never hammer them.
POLITE_DELAY_SECONDS = {"www.ycombinator.com": 2.0, "ycombinator.com": 2.0}
MAX_RETRY_AFTER_SECONDS = 60
_last_request = {}
_last_request_lock = threading.Lock()
BOARD_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


class JobBoardError(Exception):
    """The board couldn't be read (network problem, unknown board, unexpected answer). `status`: the HTTP code, if any."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class RateLimited(JobBoardError):
    """The site asked us to slow down (HTTP 429), even after waiting once. Try again on a later run."""


@dataclass
class Posting:
    title: str
    location: str
    apply_url: str
    posted_date: date
    department: str = ""
    description: str = ""       # safe HTML (jobs/html_clean.py)
    employment_type: str = ""   # "Full time", "Part time", "Internship", "Contract"
    workplace_type: str = ""    # "Remote", "Hybrid", "On-site"
    compensation: str = ""      # as the company writes it
    technical: bool = False     # the board itself labels it engineering / design / science (YC does)


def parse_careers_url(url):
    """(provider, board name) for a Greenhouse / Lever / Ashby / YC careers page, or None for any other site."""
    parts = urlsplit((url or "").strip())
    provider = HOSTS.get(parts.netloc.lower())
    segments = [part for part in parts.path.split("/") if part]
    if provider == Job.Source.YC:
        # https://www.ycombinator.com/companies/<slug> or .../companies/<slug>/jobs
        board = segments[1] if len(segments) >= 2 and segments[0] == "companies" else ""
    else:
        board = segments[0] if segments else ""
    if parts.scheme not in ("http", "https") or provider is None or not BOARD_NAME.match(board):
        return None
    if provider == Job.Source.GREENHOUSE and board.lower() == "embed":
        return None  # boards.greenhouse.io/embed/job_board?for=acme: use https://job-boards.greenhouse.io/acme instead
    return provider, board


def careers_url_for(provider, board):
    """The careers page address we store for a board, e.g. ("ashby", "linear") -> https://jobs.ashbyhq.com/linear."""
    return {
        Job.Source.GREENHOUSE: "https://job-boards.greenhouse.io/{board}",
        Job.Source.LEVER: "https://jobs.lever.co/{board}",
        Job.Source.ASHBY: "https://jobs.ashbyhq.com/{board}",
        Job.Source.YC: "https://www.ycombinator.com/companies/{board}/jobs",
    }[provider].format(board=board)


class PrivateAddress(OSError):
    """The address points inside a private network (or at this machine), which we never visit."""


def check_public(url):
    """Refuse web addresses whose host is (or resolves to) a private, loopback or otherwise internal IP address.

    The scout visits addresses that come from YC's data and the AI's answers, so a bad or tricked answer must never
    make our server read something on its own network."""
    host = urlsplit(url).hostname or ""
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except (socket.gaierror, UnicodeError) as error:
        raise PrivateAddress(f"unknown host {host!r}") from error
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if not ip.is_global:
            raise PrivateAddress(f"{host} points to a private address")


class _CheckedRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme not in ("http", "https"):
            raise PrivateAddress("redirect to a non-web address")
        check_public(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = build_opener(_CheckedRedirects)


def urlopen(request, timeout):
    """Open a public web address (redirects are checked too)."""
    check_public(request.full_url)
    return _opener.open(request, timeout=timeout)


def download(url, accept="application/json", timeout=None, max_bytes=MAX_RESPONSE_BYTES, wait_if_asked=True):
    """The body of a web page or feed as bytes. Raises JobBoardError if it can't be downloaded (or is too big).

    Polite: waits between requests to sites in POLITE_DELAY_SECONDS, and when a site answers "429 Too Many Requests"
    it waits as long as the site asks (up to a minute) and tries once more; then gives up with RateLimited.
    `wait_if_asked=False` gives up at once instead (used while the app starts, which must stay quick)."""
    for attempt in (1, 2):
        _wait_turn(url)
        request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
        try:
            with urlopen(request, timeout=timeout or TIMEOUT_SECONDS) as response:
                body = response.read(max_bytes + 1)
            break
        except HTTPError as error:
            if error.code == 429:
                if attempt == 1 and wait_if_asked:
                    time.sleep(_retry_after(error))
                    continue
                raise RateLimited(f"{urlsplit(url).netloc} asked us to slow down (HTTP 429)", status=429) from error
            raise JobBoardError(f"could not download {url} (HTTPError: {error})", status=error.code) from error
        except Exception as error:  # timeouts, DNS problems, ...
            raise JobBoardError(f"could not download {url} ({type(error).__name__}: {error})") from error
    if len(body) > max_bytes:
        raise JobBoardError("the answer is unexpectedly large")
    return body


def _wait_turn(url):
    host = urlsplit(url).netloc.lower()
    delay = POLITE_DELAY_SECONDS.get(host)
    if not delay:
        return
    with _last_request_lock:
        wait = _last_request.get(host, 0) + delay - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_request[host] = time.monotonic()


def _retry_after(error):
    try:
        seconds = float(error.headers.get("Retry-After") or 20)
    except (TypeError, ValueError, AttributeError):
        seconds = 20
    return max(1.0, min(seconds, MAX_RETRY_AFTER_SECONDS))


QUICK_TIMEOUT_SECONDS = 8
QUICK_YC_DESCRIPTIONS = 2


def fetch_jobs(provider, board, have_descriptions=(), quick=False):
    """Download and parse one board. Raises JobBoardError if it can't be read.

    `have_descriptions`: links of jobs we already have a description for. YC needs one page download per
    description, so those are not downloaded again (the importer keeps the saved description).
    `quick`: for the import while the app starts (issue #69): short timeouts, no waiting when a site asks us to slow
    down, and at most a couple of new YC descriptions (the daily GitHub Action fetches the rest)."""
    url = FEED_URLS[provider].format(board=board)
    if provider == Job.Source.YC:
        return fetch_yc_jobs(url, have_descriptions, quick=quick)
    body = download(url, timeout=QUICK_TIMEOUT_SECONDS, wait_if_asked=False) if quick else download(url)
    try:
        data = json.loads(body)
    except ValueError as error:
        raise JobBoardError("the job board did not answer with JSON") from error
    return parse_feed(provider, data)


# --- YC's job board ----------------------------------------------------------------------------------------------

PAGE_DATA = re.compile(r'data-page="([^"]*)"')


def yc_page_data(page_html):
    """The JSON that a ycombinator.com page carries in its data-page="..." attribute, as a dict."""
    if isinstance(page_html, bytes):
        page_html = page_html.decode("utf-8", errors="replace")
    match = PAGE_DATA.search(page_html)
    if not match:
        raise JobBoardError("the YC page did not contain job data")
    try:
        data = json.loads(html.unescape(match.group(1)))
        return data["props"]
    except (ValueError, KeyError, TypeError) as error:
        raise JobBoardError("the YC page's job data did not have the expected format") from error


def parse_yc_jobs_page(page_html, today=None):
    """Postings (without descriptions) from a YC company's jobs page."""
    props = yc_page_data(page_html)
    items = props.get("jobPostings")
    if not isinstance(items, list):
        raise JobBoardError("the YC page's job data did not have the expected format")
    today = today or date.today()
    postings = []
    for item in items:
        if not isinstance(item, dict):
            continue
        path = str(item.get("url") or "")
        posting = _posting(
            title=item.get("title"),
            location=item.get("location") or "",
            apply_url=YC_SITE + path if path.startswith("/companies/") else "",
            posted=_yc_age_to_date(item.get("createdAt"), today),
            department=_text(item.get("prettyRole")),
            employment_type=_employment(item.get("type")),
            workplace_type=_workplace_from_text(item.get("location")),
            compensation=" · ".join(part for part in (_text(item.get("salaryRange")), _equity(item.get("equityRange"))) if part),
        )
        if posting:
            posting.technical = str(item.get("role") or "").lower() in YC_TECHNICAL_ROLES
            postings.append(posting)
    return postings


def parse_yc_job_page(page_html):
    """Safe HTML for one YC job's description (YC stores it as Markdown)."""
    job = yc_page_data(page_html).get("job")
    if not isinstance(job, dict):
        raise JobBoardError("the YC job page did not have the expected format")
    return clean_html(markdown_to_html(job.get("description") or ""))


def fetch_yc_jobs(url, have_descriptions=(), quick=False):
    """A YC company's postings, with descriptions for new business roles (the only ones we import by default)."""
    options = {"accept": "text/html"}
    if quick:
        options.update(timeout=QUICK_TIMEOUT_SECONDS, wait_if_asked=False)
    postings = parse_yc_jobs_page(download(url, **options))
    wanted = [p for p in postings if not p.technical and classify_role(p.title, p.department) is not None
              and p.apply_url not in have_descriptions]
    for posting in wanted[:QUICK_YC_DESCRIPTIONS if quick else MAX_YC_DESCRIPTIONS]:
        try:
            posting.description = parse_yc_job_page(download(posting.apply_url, **options))
        except RateLimited:
            break  # YC wants a break: the jobs still show, their descriptions come on a later run
        except JobBoardError:
            pass  # the job still shows; its page just has no description
    return postings


def _yc_age_to_date(value, today):
    """YC says how old a posting is ("18 days", "about 1 month", "3 hours"); turn that into a date."""
    match = re.search(r"(\d+)\s*(hour|day|week|month|year)", str(value or "").lower())
    if not match:
        return today if re.search(r"(hour|minute|today)", str(value or "").lower()) else None
    number, unit = int(match.group(1)), match.group(2)
    days = {"hour": 0, "day": 1, "week": 7, "month": 30, "year": 365}[unit] * number
    return today - timedelta(days=min(days, 3650))


def _equity(value):
    text = _text(value)
    return f"{text} equity" if text else ""


def markdown_to_html(text):
    """Just enough Markdown for job descriptions: paragraphs, headings, bullet and numbered lists, bold, italic.

    The result still goes through clean_html, so whatever the text contains can't become anything but plain text in
    the allowed tags."""
    out, list_tag, paragraph = [], None, []

    def inline(line):
        line = html.escape(line, quote=False)
        line = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: f"<strong>{m.group(1) or m.group(2)}</strong>", line)
        line = re.sub(r"(?<![*\w])\*(?!\s)(.+?)(?<!\s)\*(?![*\w])", r"<em>\1</em>", line)
        return re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)  # links: keep the text only

    def flush_paragraph():
        if paragraph:
            out.append("<p>" + "<br>".join(inline(p) for p in paragraph) + "</p>")
            paragraph.clear()

    def close_list():
        nonlocal list_tag
        if list_tag:
            out.append(f"</{list_tag}>")
            list_tag = None

    for raw in str(text).replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        bullet = re.match(r"^([-*•]|\d+[.)])\s+(.*)$", line)
        heading = re.match(r"^#{1,6}\s+(.*)$", line)
        if not line:
            flush_paragraph()  # a list stays open: YC often puts a blank line between bullets
        elif heading:
            flush_paragraph()
            close_list()
            out.append(f"<h4>{inline(heading.group(1))}</h4>")
        elif bullet:
            flush_paragraph()
            tag = "ol" if bullet.group(1)[0].isdigit() else "ul"
            if list_tag != tag:
                close_list()
                out.append(f"<{tag}>")
                list_tag = tag
            out.append(f"<li>{inline(bullet.group(2))}</li>")
        else:
            close_list()
            paragraph.append(line)
    flush_paragraph()
    close_list()
    return "".join(out)


def parse_feed(provider, data):
    """Turn a provider's JSON answer into a list of Posting. Postings missing a title or a web link are skipped."""
    try:
        if provider == Job.Source.GREENHOUSE:
            raw = [_greenhouse(item) for item in data["jobs"]]
        elif provider == Job.Source.LEVER:
            raw = [_lever(item) for item in data]
        elif provider == Job.Source.ASHBY:
            raw = [_ashby(item) for item in data["jobs"] if item.get("isListed", True)]
        else:
            raise JobBoardError(f"unknown provider {provider!r}")
    except (KeyError, TypeError, AttributeError, ValueError, OverflowError, OSError) as error:
        # e.g. a missing field, or a date like NaN / year 50000 that can't be turned into a real date
        raise JobBoardError("the job board answer did not have the expected format") from error
    return [posting for posting in raw if posting is not None]


def _greenhouse(item):
    return _posting(
        title=item.get("title"),
        location=(item.get("location") or {}).get("name"),
        apply_url=item.get("absolute_url"),
        posted=_parse_date(item.get("first_published") or item.get("updated_at")),
        department=", ".join(d.get("name", "") for d in item.get("departments") or []),
        description=clean_html(item.get("content")),
        workplace_type=_workplace_from_text((item.get("location") or {}).get("name")),
    )


def _lever(item):
    categories = item.get("categories") or {}
    created_ms = item.get("createdAt")
    posted = datetime.fromtimestamp(created_ms / 1000, tz=timezone.utc).date() if isinstance(created_ms, (int, float)) else None
    return _posting(
        title=item.get("text"),
        location=categories.get("location"),
        apply_url=item.get("hostedUrl"),
        posted=posted,
        department=categories.get("department") or categories.get("team") or "",
        description=clean_html(_lever_description(item)),
        employment_type=_employment(categories.get("commitment")),
        workplace_type=_workplace(item.get("workplaceType")) or _workplace_from_text(categories.get("location")),
        compensation=_lever_pay(item.get("salaryRange")) or _text(item.get("salaryDescriptionPlain")),
    )


def _ashby(item):
    location = item.get("location") or ""
    if item.get("isRemote") and "remote" not in location.lower():
        location = f"{location} (Remote)" if location else "Remote"
    return _posting(
        title=item.get("title"),
        location=location,
        apply_url=item.get("jobUrl"),
        posted=_parse_date(item.get("publishedAt")),
        department=item.get("department") or item.get("team") or "",
        description=clean_html(item.get("descriptionHtml") or item.get("descriptionPlain")),
        employment_type=_employment(item.get("employmentType")),
        workplace_type=_workplace(item.get("workplaceType")) or ("Remote" if item.get("isRemote") else ""),
        compensation=_text((item.get("compensation") or {}).get("compensationTierSummary")
                           or (item.get("compensation") or {}).get("scrapeableCompensationSalarySummary")),
    )


def _text(value, limit=300):
    return " ".join(str(value or "").split())[:limit] if isinstance(value, (str, int, float)) else ""


EMPLOYMENT = {"fulltime": "Full time", "full time": "Full time", "parttime": "Part time", "part time": "Part time",
              "intern": "Internship", "internship": "Internship", "contract": "Contract", "contractor": "Contract",
              "temporary": "Temporary", "temp": "Temporary"}


def _employment(value):
    """'FullTime', 'Full-time', 'full time' -> 'Full time'. Unknown values are kept as written (short)."""
    text = _text(value, 50)
    key = text.lower().replace("-", " ").replace("_", " ")
    return EMPLOYMENT.get(key) or EMPLOYMENT.get(key.replace(" ", "")) or text


def _workplace(value):
    key = _text(value, 30).lower().replace("-", "").replace("_", "").replace(" ", "")
    return {"remote": "Remote", "hybrid": "Hybrid", "onsite": "On-site", "inoffice": "On-site"}.get(key, "")


def _workplace_from_text(location):
    text = _text(location).lower()
    return "Remote" if "remote" in text else "Hybrid" if "hybrid" in text else ""


def _lever_description(item):
    """Lever splits a description into an intro, titled lists ("What you'll do") and a closing part."""
    parts = [str(item.get("description") or "")]
    for block in item.get("lists") or []:
        if isinstance(block, dict):
            parts.append(f"<h3>{_text(block.get('text'), 200)}</h3><ul>{block.get('content') or ''}</ul>")
    parts.append(str(item.get("additional") or ""))
    return "".join(parts)


def _lever_pay(salary):
    """{'min': 120000, 'max': 150000, 'currency': 'USD', 'interval': 'per-year-salary'} -> '$120K – $150K a year'."""
    if not isinstance(salary, dict) or not isinstance(salary.get("min"), (int, float)):
        return ""
    symbol = {"USD": "$", "GBP": "£", "EUR": "€", "CAD": "CA$"}.get(salary.get("currency"), "")
    code = "" if symbol else f" {_text(salary.get('currency'), 3)}"
    def money(n):
        return f"{symbol}{n / 1000:.0f}K{code}" if n >= 1000 else f"{symbol}{n:g}{code}"
    high = salary.get("max") if isinstance(salary.get("max"), (int, float)) else None
    amount = money(salary["min"]) + (f" – {money(high)}" if high and high != salary["min"] else "")
    interval = str(salary.get("interval") or "")
    per = " a year" if "year" in interval else " an hour" if "hour" in interval else " a month" if "month" in interval else ""
    return amount + per


def _posting(title, location, apply_url, posted, department, description="", employment_type="", workplace_type="",
             compensation=""):
    title = " ".join((title or "").split())
    apply_url = (apply_url or "").strip()
    if not title or not apply_url.startswith(("https://", "http://")) or len(apply_url) > 500:
        return None
    return Posting(
        title=title[:200],
        location=(" ".join((location or "").split()) or "Not listed")[:200],
        apply_url=apply_url,
        posted_date=posted or date.today(),
        department=department or "",
        description=description or "",
        employment_type=employment_type or "",
        workplace_type=workplace_type or "",
        compensation=compensation or "",
    )


def _parse_date(value):
    """The date part of an ISO timestamp like '2026-10-07T15:23:54-04:00', or None."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        return None


# --- Which roles fit our users (MBA students looking at startup and VC jobs) ---------------------------------

def _has(text, *patterns):
    return any(re.search(pattern, text) for pattern in patterns)


TECHNICAL = (r"\bengineer", r"\bengineering\b", r"\bdeveloper\b", r"\bscientist\b", r"\bdesigner\b", r"\bdesign\b",
             r"\bresearch(er)?\b", r"\barchitect\b", r"\btechnician\b", r"\bdevops\b", r"\bsre\b",
             r"\bmachine learning\b", r"\bml\b", r"\binfrastructure\b", r"\bsecurity\b", r"\bit\b",
             r"\bmember of (the )?technical staff\b")

_Role = Job.RoleType

# Role rules for business titles (issue #95), checked from top to bottom: the first rule with a matching word wins.
# Each rule is (role, words that put a title in it, words that stop this rule from applying). Specific phrases come
# before general words, so for example:
#   "Product Marketing Manager"           -> Growth / Marketing (not Product)
#   "Senior Recruiter - Sales"            -> Other (a recruiting job, not a sales job)
#   "Account Executive | Strategic"       -> Sales / BD ("Strategic" means big customers, not a strategy job)
#   "Channel Partner Manager, Accounting" -> Sales / BD ("Accounting" is the kind of customer, not the job)
#   "Associate, GTM Finance"              -> Finance
#   "Growth Lead, New Product"            -> Growth / Marketing
# All words are matched as whole words (\b), so "people" doesn't match "peoplesoft" and "pr" doesn't match "product".
ROLE_RULES = (
    (_Role.PRODUCT, (r"\bproduct (manager|management|lead|owner|director)\b",
                     r"\b(head|director|vp|vice president|chief|group) of product\b", r"\bproduct\b.*\b(manager|lead)\b"),
     (r"\bmarketing\b", r"\bpartnerships?\b", r"\bcounsel\b")),
    # Strategy jobs that name another team: "Strategy & Operations", "Chief of Staff, Sales", "BizOps".
    (_Role.STRATEGY, (r"\bchief of staff\b", r"\bstrategy (&|and) op(eration)?s\b", r"\bbiz ?ops\b",
                      r"\bbusiness operations\b", r"\bfounder'?s associate\b"), ()),
    # Jobs whose other words would mislead: recruiting and people teams ("Talent Partner, GTM"), lawyers
    # ("Product Counsel"), customer success ("Customer Success Manager, Strategic") and outside consultants
    # ("Technical Consultant, Workday Financial Planning").
    (_Role.OTHER, (r"\brecruit(er|ers|ing)\b", r"\btalent\b", r"\bpeople\b", r"\bhuman resources\b", r"\bcounsel\b",
                   r"\bcustomer (success|experience|activation)\b", r"\bconsultants?\b"), ()),
    # Operations teams named after another team: "Sales Operations Lead", "Revenue Operations".
    (_Role.OPERATIONS, (r"\b(sales|revenue|marketing|gtm|go[- ]to[- ]market) op(eration)?s\b", r"\brev ?ops\b"), ()),
    (_Role.GROWTH_MARKETING, (r"\bmarket(ing|er|ers)\b", r"\bhead of brand\b",
                              r"\bbrand (manager|marketing|lead|director|strategy|strategist)\b",
                              r"\bcreative (lead|director)\b", r"\bcommunications\b", r"\bcomms\b",
                              r"\bpublic relations\b", r"\bhead of pr\b",
                              r"\bpr (manager|lead|director|specialist|associate)\b",  # not "San Juan, PR"
                              r"\bcontent (marketing|strategy|strategist|lead|manager|writer|creator)\b",
                              r"\bcommunity (manager|lead|marketing|builder)\b", r"\bsocial media\b",
                              r"\bseo\b", r"\bdemand gen(eration)?\b"), ()),
    (_Role.SALES_BD, (r"\bsales\b", r"\baccount (executive|manager|director|lead)s?\b",
                      r"\b(ae|sdr|bdr)\b", r"\bbusiness development\b", r"\bbiz ?dev\b", r"\bpartnerships?\b",
                      r"\bpartner (manager|development|account)\b", r"\bchannel\b", r"\balliances?\b",
                      r"\brelationship manager\b",
                      # Enablement only for sales teams, not "Clinical Enablement Lead".
                      r"\b(sales|revenue|gtm|go[- ]to[- ]market|partner) enablement\b"), ()),
    (_Role.VC_INVESTING, (r"\binvestment (associate|analyst|team|manager|professional|partner)\b",
                          r"\bventure (capital|partner|fellow|associate)\b", r"\binvesting\b", r"\binvestors?\b",
                          r"\bportfolio (operations|manager|support)\b", r"\bdeal ?flow\b", r"\bprivate equity\b",
                          r"\boperating partner\b", r"\bvc\b", r"\bgrowth equity\b", r"\bgrowth investments?\b",
                          r"\binvestments? (associate|analyst|team)\b", r"\bventures?\b"),
     (r"\binvestor relations\b",)),  # investor relations is a finance job: see the next rule
    (_Role.FINANCE, (r"\bfinance\b", r"\bfp&a\b",
                     r"\bfinancial (analyst|analysis|planning|reporting|controller|operations)\b",
                     r"\baccounting\b", r"\baccountant\b", r"\bcontroller\b", r"\bcomptroller\b", r"\btax\b",
                     r"\baudit(or)?\b", r"\btreasury\b", r"\bpayroll\b", r"\bcfo\b", r"\bchief financial officer\b",
                     r"\bbookkeep(er|ing)\b", r"\bcredit (analyst|risk|manager)\b", r"\bunderwrit(er|ing)\b",
                     r"\baccounts (payable|receivable)\b", r"\binvestor relations\b"), ()),
    (_Role.STRATEGY, (r"\bstrateg(y|ic|ist)\b", r"\bcorporate development\b", r"\bcorp ?dev\b", r"\bm&a\b"), ()),
    (_Role.OPERATIONS, (r"\boperations\b", r"\bops\b", r"\bprogram manager\b", r"\bsupply chain\b", r"\blogistics\b",
                        r"\bimplementation\b", r"\bprocurement\b", r"\bworkplace\b", r"\bfacilities\b"), ()),
    (_Role.GROWTH_MARKETING, (r"\bgrowth\b",), ()),
    (_Role.SALES_BD, (r"\bgo[- ]to[- ]market\b", r"\bgtm\b"), ()),
    # Other business roles we still import (they may suit an MBA), shown as "Other".
    # ("Content Moderator" and "Community Health Worker" land here, not in Growth / Marketing.)
    (_Role.OTHER, (r"\bfinancial\b", r"\bcontent\b", r"\bcommunity\b", r"\bpartners?\b", r"\bpolicy\b",
                   r"\banalyst\b", r"\bassociate\b", r"\bmanager\b", r"\blead\b", r"\bhead of\b", r"\badvisor\b"), ()),
)


def classify_role(title, department=""):
    """Our role type for a job title, or None for roles we don't import by default (engineering, design, ...).

    Simple whole-word checks on the title: engineering / design / research titles are skipped (None); then the
    first rule in ROLE_RULES that matches gives the role. Titles that match no rule are skipped too.
    """
    text = f" {title.lower()} "
    if _has(text, *TECHNICAL):
        return None
    for role, words, unless in ROLE_RULES:
        if _has(text, *words) and not _has(text, *unless):
            return role
    return None
