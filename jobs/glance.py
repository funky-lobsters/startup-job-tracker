"""'At a glance': the AI turns a long job description into short, fixed sections you can read in 30 seconds.

How it works:
- We send the job's title, company, location and pay, plus the description as plain text, to the LLM through
  OpenRouter (server only), and ask for structured output: a JSON object with fixed fields (SCHEMA below).
- Our code checks the answer before saving it: only the expected fields, at most a few short bullets each,
  no empty text. Anything else is an AIError and the page simply shows the full description.
- The summary is saved on the job with a fingerprint of what we sent. It is made once per job (and again only if
  the description or the AI model changes), so each job costs one small AI call.
- The AI only summarises what the company wrote: the prompt forbids adding facts, and the full description is
  always one click away on the page.

Tests replace `call_openrouter` with a fake: they never call the real AI.
"""

import hashlib
import json

from django.conf import settings
from django.utils import timezone

from recommendations.ai import AIError, call_openrouter

from .html_clean import to_text

LIST_FIELDS = {"what_youll_do": 4, "must_haves": 4, "nice_to_haves": 3}  # field -> most bullets kept
TEXT_FIELDS = ["pay_and_perks", "good_fit_if"]
MAX_BULLET = 160
MAX_TEXT = 220

SCHEMA = {
    "name": "job_at_a_glance",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "what_youll_do": {"type": "array", "items": {"type": "string"},
                              "description": "2-4 bullets: the main things this person will do."},
            "must_haves": {"type": "array", "items": {"type": "string"},
                           "description": "2-4 bullets: requirements the company says are essential."},
            "nice_to_haves": {"type": "array", "items": {"type": "string"},
                              "description": "0-3 bullets: things the company calls a plus. Empty if none."},
            "pay_and_perks": {"type": "string",
                              "description": "One short line on pay, equity and perks, only if mentioned; else empty."},
            "good_fit_if": {"type": "string",
                            "description": "One sentence: what kind of background this role suits, from the text."},
        },
        "required": list(LIST_FIELDS) + TEXT_FIELDS,
        "additionalProperties": False,
    },
}

SYSTEM_PROMPT = (
    "You summarise startup job postings for busy graduate students who want to decide in 30 seconds whether to "
    "apply. Use only facts stated in the posting; never invent requirements, pay or perks. Write short, plain "
    "bullets (under 15 words each), no marketing language, no repeating the company name in every bullet. "
    "If the posting doesn't mention something, leave that field empty."
)


def build_messages(job):
    facts = [f"Job title: {job.title}", f"Company: {job.company.name}"]
    if job.company.description:
        facts.append(f"What the company does: {job.company.description}")
    for label, value in [("Location", job.location), ("Work type", job.workplace_type),
                         ("Employment", job.employment_type), ("Pay (from the job board)", job.compensation),
                         ("Department", job.department)]:
        if value:
            facts.append(f"{label}: {value}")
    posting = "\n".join(facts) + "\n\nJob description:\n" + to_text(job.description)
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": posting}]


def fingerprint(job):
    """Changes whenever the summary would come out differently: the text we send, or the model."""
    payload = json.dumps({"model": settings.OPENROUTER_MODEL, "messages": build_messages(job)}, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def parse_glance(reply_text):
    """Check the AI's JSON and keep only short, non-empty text in the expected fields. Raises AIError."""
    try:
        data = json.loads(reply_text)
        if not isinstance(data, dict):
            raise TypeError("not an object")
    except (ValueError, TypeError) as error:
        raise AIError("The AI summary was not in the expected format") from error

    glance = {}
    for field, most in LIST_FIELDS.items():
        items = data.get(field) if isinstance(data.get(field), list) else []
        bullets = [" ".join(str(item).split())[:MAX_BULLET] for item in items if isinstance(item, str)]
        glance[field] = [b for b in bullets if b][:most]
    for field in TEXT_FIELDS:
        value = data.get(field)
        glance[field] = " ".join(value.split())[:MAX_TEXT] if isinstance(value, str) else ""
    if not glance["what_youll_do"] and not glance["must_haves"]:
        raise AIError("The AI summary was empty")
    return glance


def glance_is_current(job):
    return bool(job.glance) and job.glance_fingerprint == fingerprint(job)


def needs_glance(job):
    """True if this job has a description but no up-to-date summary (and the AI is set up)."""
    return bool(job.description and settings.OPENROUTER_API_KEY) and not glance_is_current(job)


def make_glance(job):
    """Ask the AI for the summary, save it on the job and return it. Raises AIError (the job is left unchanged)."""
    messages = build_messages(job)
    glance = parse_glance(call_openrouter(messages, schema=SCHEMA))
    job.glance = glance
    job.glance_fingerprint = fingerprint(job)
    job.glance_at = timezone.now()
    job.save(update_fields=["glance", "glance_fingerprint", "glance_at"])
    return glance
