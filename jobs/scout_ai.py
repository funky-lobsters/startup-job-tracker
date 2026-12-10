"""The AI half of the startup scout (issue #108): it searches the web, our code decides what to believe.

Two questions go to the LLM through OpenRouter (server only), each with web search switched on and a fixed answer
format (structured output):

1. `find_startups(topic)`: "which startups announced a pre-seed, seed or Series A round recently?" -> names and websites.
2. `look_up_company(...)`: "what stage is this startup, what industry, where is it, where is its careers page?"

The AI never adds a company or a job by itself. Everything it says is checked by our code before it is used:
websites must be real web addresses, stages and industries must be one of ours, and a careers page is only used if
`jobs/scout.py` can actually read open jobs from it. Anything else is dropped.

Tests replace `call_openrouter` with a fake: they never call the real AI.
"""

import json
from datetime import date
from urllib.parse import urlsplit

from recommendations.ai import AIError, call_openrouter

from .models import Company

SEARCH_RESULTS = 6            # web results the AI reads per question (cost: billed per search)
AI_TIMEOUT_SECONDS = 90       # web search answers take longer than plain ones
MAX_STARTUPS_PER_SEARCH = 15

# Topics for the daily news search; one or more per run, taking turns day by day.
NEWS_TOPICS = [
    "fintech", "climate and energy", "healthcare and digital health", "AI and data infrastructure",
    "B2B software and vertical SaaS", "consumer and commerce", "education", "robotics, mobility and logistics",
    "venture capital funds hiring investment analysts or associates",
]

FIND_SCHEMA = {
    "name": "startups_found",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "startups": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "website": {"type": "string", "description": "The company's own website, e.g. https://acme.com"},
                        "news": {"type": "string", "description": "One line: the round, amount and date, as reported."},
                    },
                    "required": ["name", "website", "news"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["startups"],
        "additionalProperties": False,
    },
}

STAGES = [choice for choice, _ in Company.Stage.choices]
INDUSTRIES = [choice for choice, _ in Company.Industry.choices]

LOOKUP_SCHEMA = {
    "name": "startup_profile",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "stage": {"type": "string", "enum": STAGES + ["unknown"],
                      "description": "Latest funding stage: pre_seed, seed, series_a, series_b_plus (Series B or later, "
                                     "or public), or unknown if no source says."},
            "industry": {"type": "string", "enum": INDUSTRIES},
            "location": {"type": "string", "description": "Headquarters city, e.g. 'New York, NY' or 'London, UK'."},
            "description": {"type": "string", "description": "One plain sentence: what the company does."},
            "careers_url": {"type": "string", "description": "Link to its jobs / careers page, or empty if not found."},
            "is_vc_fund": {"type": "boolean"},
        },
        "required": ["stage", "industry", "location", "description", "careers_url", "is_vc_fund"],
        "additionalProperties": False,
    },
}


def find_startups(topic, today=None):
    """Startups in `topic` that announced an early round recently: [{"name", "website", "news"}], checked."""
    today = today or date.today()
    messages = [
        {"role": "system", "content": (
            "You research startup funding news for MBA students looking for jobs at young startups. Only report "
            "companies that sources in your web search results actually mention. Never guess a website: give the "
            "company's own website exactly as the sources show it, or leave the company out.")},
        {"role": "user", "content": (
            f"Today is {today:%B %d, %Y}. Find up to {MAX_STARTUPS_PER_SEARCH} startups in {topic} that announced a "
            "pre-seed, seed or Series A funding round in the last 60 days. Prefer lesser-known companies that are "
            "hiring. For each give the name, its own website and one line on the round.")},
    ]
    return parse_startups(ask(messages, FIND_SCHEMA))


def ask(messages, schema):
    """Ask with web search and a fixed answer format. Not every model takes both at once, so if that fails, ask again
    with the format written into the prompt and take the JSON out of the reply. Our parse_* checks run either way."""
    try:
        return call_openrouter(messages, schema=schema, web_search=SEARCH_RESULTS, timeout=AI_TIMEOUT_SECONDS)
    except AIError as error:
        if error.status not in (400, 422):
            raise  # timeouts, no key, no credits, server errors: asking again would only cost more
        instruction = ("Reply with only a JSON object, no other text, following this JSON Schema:\n"
                       + json.dumps(schema["schema"]))
        reply = call_openrouter(messages + [{"role": "user", "content": instruction}], web_search=SEARCH_RESULTS,
                                timeout=AI_TIMEOUT_SECONDS, structured=False)
        return extract_json(reply)


def extract_json(text):
    """The JSON object in a reply that may wrap it in ```json fences or a sentence."""
    text = str(text or "")
    start, end = text.find("{"), text.rfind("}")
    return text[start:end + 1] if 0 <= start < end else text


def parse_startups(reply_text):
    try:
        items = json.loads(reply_text)["startups"]
        if not isinstance(items, list):
            raise TypeError("startups is not a list")
    except (ValueError, KeyError, TypeError) as error:
        raise AIError("The AI's startup list was not in the expected format") from error
    found, seen = [], set()
    for item in items[:MAX_STARTUPS_PER_SEARCH * 2]:
        if not isinstance(item, dict):
            continue
        name = " ".join(str(item.get("name") or "").split())[:200]
        website = clean_website(item.get("website"))
        if not name or not website or domain_of(website) in seen:
            continue  # nameless, no usable website, or listed twice
        seen.add(domain_of(website))
        found.append({"name": name, "website": website, "news": " ".join(str(item.get("news") or "").split())[:300]})
    return found[:MAX_STARTUPS_PER_SEARCH]


def look_up_company(name, website, known=""):
    """Stage, industry, location, one-line description and careers page for one startup (checked). Raises AIError."""
    messages = [
        {"role": "system", "content": (
            "You look up facts about startups for a job board. Use only what your web search results say. If the "
            "sources don't say something, answer 'unknown' for stage and leave text fields empty. Never invent a "
            "careers page link.")},
        {"role": "user", "content": (
            f"Company: {name}\nWebsite: {website}\n" + (f"What we already know: {known}\n" if known else "") +
            "What is its latest funding stage, its industry, its headquarters city, what it does (one sentence), "
            "and the link to its careers / jobs page? Is it a venture capital fund rather than a startup?")},
    ]
    return parse_profile(ask(messages, LOOKUP_SCHEMA))


def parse_profile(reply_text):
    try:
        data = json.loads(reply_text)
        if not isinstance(data, dict):
            raise TypeError("not an object")
    except (ValueError, TypeError) as error:
        raise AIError("The AI's company profile was not in the expected format") from error

    def text(field, limit):
        value = data.get(field)
        return " ".join(value.split())[:limit] if isinstance(value, str) else ""

    stage = data.get("stage") if data.get("stage") in STAGES else ""
    industry = data.get("industry") if data.get("industry") in INDUSTRIES else ""
    if data.get("is_vc_fund") is True:
        industry, stage = Company.Industry.INVESTING, ""
    return {
        "stage": stage,
        "industry": industry,
        "location": text("location", 200),
        "description": text("description", 400),
        "careers_url": clean_website(data.get("careers_url"), keep_path=True),
        "is_vc_fund": data.get("is_vc_fund") is True,
    }


def clean_website(value, keep_path=False):
    """A web address we're willing to visit: http(s), a real-looking host name. Else ''."""
    value = str(value or "").strip()
    if value and "://" not in value:
        value = "https://" + value
    try:
        parts = urlsplit(value)
    except ValueError:
        return ""
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or "." not in host or len(value) > 500 or parts.username or parts.port:
        return ""
    if host in ("localhost",) or host.replace(".", "").isdigit() or host.endswith((".local", ".internal", ".test", ".example")):
        return ""  # never let an AI answer point our server at itself or at a private address
    if keep_path:
        return value
    return f"https://{host}"


def domain_of(url):
    """'https://www.Acme.com/about' -> 'acme.com'."""
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""
    return host.removeprefix("www.")
