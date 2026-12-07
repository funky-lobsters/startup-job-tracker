"""AI job recommendations through OpenRouter (https://openrouter.ai).

Only the server calls the AI; the browser never sees the API key.

How it works:
1. We describe the user's profile (their sentence and chips) and up to 100 open jobs (each with its id) to the model.
   The jobs are the best matches for the profile's chips, real companies only (recommendations/candidates.py).
2. We ask for *structured output*: JSON shaped like {"recommendations": [{"job_id": 3, "reason": "..."}]}.
3. We check every answer against our own database: unknown job ids are dropped, duplicates are
   dropped, at most 5 are kept. So the AI can only ever point at jobs that really exist.

Any problem (no API key, network error, timeout, bad JSON) raises AIError, and the page shows a
friendly message instead of crashing. Tests replace `call_openrouter` with a fake: they never call the real AI.
"""

import hashlib
import json
import logging
import urllib.error
import urllib.request

from django.conf import settings

logger = logging.getLogger(__name__)

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MAX_RECOMMENDATIONS = 5
MAX_JOBS_SENT = 100  # keeps the prompt (and the cost) small: the best-matching 100, see candidates.py
MAX_REASON_LENGTH = 300

# JSON Schema the model's answer must follow (OpenRouter "structured outputs").
RESPONSE_SCHEMA = {
    "name": "job_recommendations",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "recommendations": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "job_id": {"type": "integer", "description": "The id of a job from the list."},
                        "reason": {"type": "string", "description": "One sentence on why it fits this person."},
                    },
                    "required": ["job_id", "reason"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["recommendations"],
        "additionalProperties": False,
    },
}

SYSTEM_PROMPT = (
    "You help MBA students find startup and VC jobs. Given a job seeker's profile and a list of open jobs, "
    f"pick up to {MAX_RECOMMENDATIONS} jobs that fit the profile best, best fit first. For each, write one short "
    "sentence, addressed to the job seeker as 'you', explaining why it fits. Only use job ids from the list. "
    "If nothing fits, return an empty list."
)


class AIError(Exception):
    """The AI could not give us usable recommendations (not configured, unreachable, slow or nonsense).
    `status`: OpenRouter's HTTP error code, if it answered with one (e.g. 400 for a request it doesn't accept)."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def describe_profile(profile):
    """The profile as the student sees it today (#113): their sentence and their chips. "background" is left out
    because profiles/understand.py only derives it from the sentence, which is already sent; "skills" is no longer
    shown or edited on the profile page, so the student can't see or fix what's in it."""
    return "\n".join(
        [
            f"What they are looking for, in their own words: {profile.about.strip() or '(not given)'}",
            f"Preferred role types: {', '.join(profile.role_type_labels()) or '(any)'}",
            f"Preferred industries: {', '.join(profile.industry_labels()) or '(any)'}",
            f"Preferred company stages: {', '.join(profile.stage_labels()) or '(any)'}",
            f"Preferred locations: {', '.join(profile.location_list()) or '(any)'}",
            f"Keywords: {', '.join(profile.keywords) or '(none)'}",
        ]
    )


def describe_jobs(jobs):
    lines = []
    for job in jobs:
        company = job.company
        about_company = ", ".join(
            part for part in [company.get_stage_display() or "unknown stage", company.get_industry_display()] if part
        )
        lines.append(
            f"- id {job.id}: {job.title} at {company.name} ({about_company}), {job.location}, "
            f"{job.get_role_type_display()}"
        )
    return "\n".join(lines)


def build_messages(profile, jobs):
    user_prompt = f"Job seeker profile:\n{describe_profile(profile)}\n\nOpen jobs:\n{describe_jobs(jobs)}"
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user_prompt}]


def fingerprint(messages):
    """A short code that changes whenever what we would send the AI changes (profile, jobs or model)."""
    payload = json.dumps({"model": settings.OPENROUTER_MODEL, "messages": messages}, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def call_openrouter(messages, schema=None, web_search=None, timeout=None, structured=True):
    """Send the messages to OpenRouter and return the model's reply text. Raises AIError on any failure.

    `schema` is the JSON shape the reply must follow (structured output); the recommendations' shape by default.
    Also used by the job page's "At a glance" summary (jobs/glance.py) and the startup scout (jobs/scout_ai.py).
    `web_search` (a number of results, e.g. 5) lets the model search the web first (OpenRouter's web plugin; billed
    per search on top of the model). `structured=False` sends no answer format (the prompt must ask for JSON)."""
    if not settings.OPENROUTER_API_KEY:
        raise AIError("OPENROUTER_API_KEY is not set")

    payload = {
        "model": settings.OPENROUTER_MODEL,
        "messages": messages,
        "response_format": {"type": "json_schema", "json_schema": schema or RESPONSE_SCHEMA},
        "temperature": 0.2,
    }
    if not structured:
        del payload["response_format"]
    if web_search:
        payload["plugins"] = [{"id": "web", "max_results": int(web_search)}]
    request = urllib.request.Request(
        OPENROUTER_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {settings.OPENROUTER_API_KEY}",
            "Content-Type": "application/json",
            "X-Title": "Funky Lobsters job tracker",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout or settings.OPENROUTER_TIMEOUT_SECONDS) as response:
            body = json.loads(response.read().decode("utf-8"))
        return body["choices"][0]["message"]["content"]
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, IndexError, TypeError) as error:
        # Log the kind of error, never the API key.
        logger.warning("OpenRouter call failed: %s", type(error).__name__)
        raise AIError("OpenRouter call failed", status=getattr(error, "code", None)) from error


def parse_recommendations(reply_text, jobs):
    """Turn the model's JSON reply into [(job, reason), ...], keeping only real, distinct jobs (max 5)."""
    try:
        data = json.loads(reply_text)
        items = data["recommendations"]
        if not isinstance(items, list):
            raise TypeError("recommendations is not a list")
    except (ValueError, KeyError, TypeError) as error:
        raise AIError("The AI reply was not in the expected format") from error

    jobs_by_id = {job.id: job for job in jobs}
    results, seen = [], set()
    for item in items:
        if not isinstance(item, dict):
            continue
        job = jobs_by_id.get(item.get("job_id"))
        reason = str(item.get("reason") or "").strip()[:MAX_REASON_LENGTH]
        if job is None or job.id in seen or not reason:
            continue  # the AI named a job we don't have, repeated one, or gave no reason
        seen.add(job.id)
        results.append((job, reason))
        if len(results) == MAX_RECOMMENDATIONS:
            break
    return results
