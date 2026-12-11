"""How well a job fits someone's search (AI-personalised board, Bemnet, Dec 2).

The AI reads the person's sentence once (profiles/understand.py); after that, ranking is plain, fast code with no
AI call: each job gets points for what it has in common with their preferences, and the reasons are shown
("Matches: Product · Fintech · New York"). So the board stays instant, cheap and explainable.

Points: role type 3, industry 3, stage 3, location 2, each keyword found in the job 1 (at most 2).
Stage counts as much as role and industry (Dec 11 UX check): someone who picks Seed or Series A should see
early-stage jobs before a big Series B+ company that only shares their city.
"""

import re

WEIGHTS = {"role": 3, "industry": 3, "stage": 3, "location": 2, "keyword": 1}
GOOD_MATCH = 5  # e.g. role + location, or role + industry: counted as a "match" on the Jobs page
MAX_KEYWORD_HITS = 2


def _location_hit(job, places):
    text = f"{job.location} {job.workplace_type}".lower()
    for place in places:
        p = place.lower()
        if p in ("remote", "anywhere") and "remote" in text:
            return place
        aliases = {"new york": ["new york", "nyc"], "nyc": ["new york", "nyc"], "sf": ["san francisco"],
                   "bay area": ["san francisco", "oakland", "palo alto", "mountain view"]}.get(p, [p])
        if any(alias in text for alias in aliases):
            return place
    return None


def match(job, profile):
    """(score, reasons) for one job; reasons are short labels in a fixed order. (0, []) if nothing matches."""
    if profile is None:
        return 0, []
    score, reasons = 0, []
    if job.role_type in profile.preferred_role_types:
        score += WEIGHTS["role"]
        reasons.append(job.get_role_type_display())
    if job.company.industry and job.company.industry in profile.preferred_industries:
        score += WEIGHTS["industry"]
        reasons.append(job.company.get_industry_display())
    if job.company.stage and job.company.stage in profile.preferred_stages:
        score += WEIGHTS["stage"]
        reasons.append(job.company.get_stage_display())
    place = _location_hit(job, profile.location_list())
    if place:
        score += WEIGHTS["location"]
        reasons.append(place)
    haystack = f"{job.title} {job.department} {job.company.description} {job.compensation}".lower()
    hits = [kw for kw in profile.keywords if re.search(rf"\b{re.escape(kw.lower())}\b", haystack)]
    for kw in hits[:MAX_KEYWORD_HITS]:
        score += WEIGHTS["keyword"]
        reasons.append(kw)
    return score, reasons


def rank(jobs, profile):
    """Jobs as [(job, score, reasons)], best match first; ties keep the original order (newest first)."""
    scored = [(job, *match(job, profile)) for job in jobs]
    return sorted(scored, key=lambda item: -item[1])
