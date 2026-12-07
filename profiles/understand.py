"""Turn a person's one or two sentences ("what are you looking for?") into preferences the board can use.

The AI (OpenRouter, server only) must answer with structured output: role types, industries and company stages
picked from OUR lists only (the JSON schema lists the allowed values), plus a few locations and keywords.
Our code checks the answer again (unknown values are dropped, lists are capped) before saving it on the profile.
The person sees the result as chips they can remove or add to, so the AI's reading is never final.

Tests replace `call_openrouter` with a fake: they never call the real AI.
"""

import json

from django.utils import timezone

from jobs.models import Company
from recommendations.ai import AIError, call_openrouter

from .models import ROLE_TYPE_CHOICES, STAGE_CHOICES

ROLE_KEYS = [key for key, _ in ROLE_TYPE_CHOICES]
STAGE_KEYS = [key for key, _ in STAGE_CHOICES]
INDUSTRY_KEYS = list(Company.Industry.values)
MAX_LOCATIONS = 5
MAX_KEYWORDS = 6


def _enum_list(keys, description):
    return {"type": "array", "items": {"type": "string", "enum": keys}, "description": description}


SCHEMA = {
    "name": "job_search_preferences",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "role_types": _enum_list(ROLE_KEYS, "Role types they want. product, operations, strategy (incl. chief of "
                                     "staff, bizops, founder's associate), vc_investing, finance (incl. FP&A, "
                                     "accounting, strategic finance), growth_marketing (incl. growth, brand, content), "
                                     "sales_bd (incl. business development, partnerships, account executive), "
                                     "other. Empty if not said."),
            "industries": _enum_list(INDUSTRY_KEYS, "Industries they mention or clearly imply. Empty if not said."),
            "stages": _enum_list(STAGE_KEYS, "Company stages: pre_seed, seed, series_a, series_b_plus. 'Early-stage' "
                                 "means pre_seed, seed and series_a. Empty if not said."),
            "locations": {"type": "array", "items": {"type": "string"},
                          "description": "Cities or 'Remote', as short names like 'New York', 'Boston', 'Remote'."},
            "keywords": {"type": "array", "items": {"type": "string"},
                         "description": "Up to 6 short phrases (1-3 words) for other wishes, e.g. 'equity', "
                                        "'B2B', 'first PM', 'visa sponsorship', 'AI'. Not repeats of the above."},
            "background": {"type": "string",
                           "description": "One short sentence about their background, if they gave one; else empty."},
        },
        "required": ["role_types", "industries", "stages", "locations", "keywords", "background"],
        "additionalProperties": False,
    },
}

SYSTEM_PROMPT = (
    "You help graduate students find startup and VC jobs. Read what the person says they are looking for and turn "
    "it into search preferences. Only use what they said or clearly implied; never guess extra preferences. "
    "Use only the allowed values for role types, industries and stages."
)


def build_messages(about):
    return [{"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"What I'm looking for:\n{about.strip()[:1000]}"}]


def _short_list(values, limit, max_len=40):
    out = []
    for value in values if isinstance(values, list) else []:
        text = " ".join(str(value).split())[:max_len] if isinstance(value, str) else ""
        if text and text.lower() not in (v.lower() for v in out):
            out.append(text)
    return out[:limit]


def parse_preferences(reply_text):
    """Check the AI's JSON: keep only allowed role types, industries and stages; cap the free-text lists."""
    try:
        data = json.loads(reply_text)
        if not isinstance(data, dict):
            raise TypeError("not an object")
    except (ValueError, TypeError) as error:
        raise AIError("The AI answer was not in the expected format") from error

    def allowed(field, keys):
        chosen = data.get(field) if isinstance(data.get(field), list) else []
        return [key for key in keys if key in chosen]  # our order, no duplicates, nothing unknown

    return {
        "role_types": allowed("role_types", ROLE_KEYS),
        "industries": allowed("industries", INDUSTRY_KEYS),
        "stages": allowed("stages", STAGE_KEYS),
        "locations": _short_list(data.get("locations"), MAX_LOCATIONS),
        "keywords": _short_list(data.get("keywords"), MAX_KEYWORDS, max_len=30),
        "background": " ".join(str(data.get("background") or "").split())[:300],
    }


def understand(profile, about):
    """Ask the AI to read `about`, save the preferences on the profile, return them. Raises AIError (profile unchanged
    except for the saved sentence)."""
    profile.about = about.strip()[:1000]
    profile.save()
    prefs = parse_preferences(call_openrouter(build_messages(profile.about), schema=SCHEMA))
    profile.preferred_role_types = prefs["role_types"]
    profile.preferred_industries = prefs["industries"]
    profile.preferred_stages = prefs["stages"]
    profile.preferred_locations = ", ".join(prefs["locations"])
    profile.keywords = prefs["keywords"]
    if prefs["background"]:
        profile.background = prefs["background"]
    profile.understood_at = timezone.now()
    profile.save()
    return prefs
