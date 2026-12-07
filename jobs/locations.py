"""Group raw job-board locations into a short list of places for the Location filter (issue #117).

Job boards write the same city many ways: "New York", "New York, NY", "New York City, NY", "New York, NY (HQ) (Remote)",
"San Francisco, CA, New York, NY, Portland, OR, or Remote within United States"... Filtering on the exact text missed
most jobs, so the filter now works with places:

- Each known place has a short name and a pattern (any case) that finds it inside a location. A job listed in several
  cities belongs to each of them, and anything that mentions "remote" also belongs to **Remote**.
- A location that names no known city (e.g. "Hyderabad", "Europe (Remote)") still gets a place of its own, made from
  its first part, so no job disappears from the filter.

Pure functions, no database: the view calls them on the jobs it already loaded.
"""

import re
import unicodedata

# (key used in the address, label shown in the dropdown, pattern that finds it in a location text)
KNOWN_PLACES = [
    ("new-york", "New York", r"\bnew york\b|\bnyc\b|\bbrooklyn\b|\bmanhattan\b"),
    ("san-francisco", "San Francisco", r"\bsan francisco\b|\bsf bay area\b|\bsan francisco bay area\b"),
    ("boston", "Boston", r"\bboston\b|\bcambridge, ma\b"),
    ("new-haven", "New Haven", r"\bnew haven\b"),
    ("washington-dc", "Washington, D.C.", r"\bwashington,? d\.?c\b|\bwashington dc\b"),
    ("chicago", "Chicago", r"\bchicago\b"),
    ("austin", "Austin", r"\baustin\b"),
    ("seattle", "Seattle", r"\bseattle\b"),
    ("los-angeles", "Los Angeles", r"\blos angeles\b"),
    ("pittsburgh", "Pittsburgh", r"\bpittsburgh\b"),
    ("portland", "Portland", r"\bportland\b"),
    ("toronto", "Toronto", r"\btoronto\b"),
    ("london", "London", r"\blondon\b"),
    ("berlin", "Berlin", r"\bberlin\b"),
    ("stockholm", "Stockholm", r"\bstockholm\b"),
    ("singapore", "Singapore", r"\bsingapore\b"),
    ("sydney", "Sydney", r"\bsydney\b"),
    ("mexico-city", "Mexico City", r"\bmexico city\b"),
]
REMOTE = ("remote", "Remote")
_PATTERNS = [(key, label, re.compile(pattern, re.IGNORECASE)) for key, label, pattern in KNOWN_PLACES]
_LABELS = {key: label for key, label, _ in KNOWN_PLACES} | {REMOTE[0]: REMOTE[1]}

# Words job boards write where a location goes that are never places: work
# arrangements and non-answers (issue #132). A piece of location text that is
# exactly one of these gets no place, so the filter never shows them.
_NEVER_PLACES = {
    "hybrid",
    "on-site",
    "onsite",
    "in-office",
    "office",
    "full-time",
    "part-time",
    "n/a",
    "tbd",
    "anywhere",
}


def _slug(text):
    """Address key for a place: "São Paulo" -> "sao-paulo". Empty for text with no letters or digits ("—")."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")


_NEVER_PLACE_SLUGS = {_slug(word) for word in _NEVER_PLACES}


def _fallback_place(part):
    """A place for a piece of location text that names no known city, or None (e.g. "Remote", "—")."""
    base = re.sub(r"\([^)]*\)", " ", part).split(",")[0]
    base = " ".join(base.split())
    if not base or re.search(r"\bremote\b", base, re.IGNORECASE):
        return None
    key = _slug(base)
    if key in _NEVER_PLACE_SLUGS:
        return None
    return (key, base) if key and key != REMOTE[0] else None


def places_in(location):
    """The places a location belongs to, as {key: label}. Empty only for text with no usable place ("—")."""
    text = location or ""
    found = {key: label for key, label, pattern in _PATTERNS if pattern.search(text)}
    if re.search(r"\bremote\b", text, re.IGNORECASE):
        found[REMOTE[0]] = REMOTE[1]
    # Pieces that name no known city still get a place of their own ("Hyderabad", "Europe (Remote)",
    # the "Paris" in "London or Paris"), so no job disappears from the filter.
    # Split on ";", "/", "|" and " or ", remembering which separator came before each piece.
    # "/" between letters stays in the piece, so "N/A" is one piece, not "N" and "A" (issue #132).
    # A two-letter state abbreviation before " or " ("Bend, OR or Boise") is not the word "or":
    # a separator followed by another "or" is the state, so the split moves to the real word.
    pieces = re.split(r"(;|(?<!\w)/|\||\s+or\s+(?!or\b))", text, flags=re.IGNORECASE)
    after_remote, separator = False, ""
    for i, part in enumerate(pieces):
        if i % 2:  # a separator
            separator = part.strip().lower()
            continue
        # "Remote within Canada or United States": a piece joined by "or" to a "Remote ..." piece still describes
        # the remote area, so it is not a place of its own. After ";" or "/" a new place starts.
        continues_remote = after_remote and separator == "or"
        after_remote = bool(re.search(r"\bremote\b", part, re.IGNORECASE)) or continues_remote
        if continues_remote:
            continue
        if not any(pattern.search(part) for _, _, pattern in _PATTERNS):
            place = _fallback_place(part)
            if place:
                found.setdefault(*place)
    return found


def place_options(location_counts):
    """Dropdown choices from {raw location: number of jobs}: [(key, label, number of jobs)], biggest places first.

    A job listed in two places counts once in each of them. "Remote" comes after the cities.
    """
    totals, labels = {}, {}
    for location, count in location_counts.items():
        for key, label in places_in(location).items():
            totals[key] = totals.get(key, 0) + count
            labels.setdefault(key, label)
    ordered = sorted(totals, key=lambda key: (key == REMOTE[0], -totals[key], labels[key]))
    return [(key, labels[key], totals[key]) for key in ordered]


def resolve_place(value, option_keys):
    """The place key for an address value, or "". Accepts a key ("new-york") or, for old links, raw text
    ("New York, NY"), which is mapped to its first city (or Remote). Unknown values are ignored."""
    value = (value or "").strip()
    if value in option_keys:
        return value
    places = places_in(value)
    for key in places:
        if key != REMOTE[0] and key in option_keys:
            return key
    return REMOTE[0] if REMOTE[0] in places and REMOTE[0] in option_keys else ""
