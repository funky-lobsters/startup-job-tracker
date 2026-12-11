"""Group raw job-board locations into a short list of places for the Location filter (issue #117).

Job boards write the same city many ways: "New York", "New York, NY", "New York City, NY", "New York, NY (HQ) (Remote)",
"San Francisco, CA, New York, NY, Portland, OR, or Remote within United States"... Filtering on the exact text missed
most jobs, so the filter now works with places:

- Each known place has a short name and a pattern (any case) that finds it inside a location. A job listed in several
  cities belongs to each of them, and anything that mentions "remote" also belongs to **Remote**.
- A location that names no known city (e.g. "Hyderabad", "Europe (Remote)") still gets a place of its own, made from
  its first part, so no job disappears from the filter.

`short_location` (issue #149) turns the same raw text into a short label for job lists: "San Francisco + 2 more · Remote"
instead of "San Francisco, CA, New York, NY, Portland, OR, or Remote within Canada or United States". Only the display
changes; the stored text, the job's own page and the filter keep the full location.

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

# Words that describe the work arrangement, not a place, so they never become a dropdown option (issue #132).
_NEVER_PLACES = {
    "hybrid", "on-site", "onsite", "in-office", "office", "full-time", "part-time", "na", "tbd", "anywhere",
}


def _slug(text):
    """Address key for a place: "São Paulo" -> "sao-paulo". Empty for text with no letters or digits ("—")."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")


def _fallback_place(part):
    """A place for a piece of location text that names no known city, or None (e.g. "Remote", "—")."""
    base = re.sub(r"\([^)]*\)", " ", part).split(",")[0]
    base = " ".join(base.split())
    if not base or re.search(r"\bremote\b", base, re.IGNORECASE):
        return None
    key = _slug(base)
    return (key, base) if key and key != REMOTE[0] and key not in _NEVER_PLACES else None


def places_in(location):
    """The places a location belongs to, as {key: label}. Empty only for text with no usable place ("—")."""
    text = location or ""
    # "N/A" (not applicable) is one token, not two places "N" and "A" (issue #132).
    text = re.sub(r"\bn\s*/\s*a\b", " ", text, flags=re.IGNORECASE)
    # "Bend, OR or Boise, ID": a two-letter state before " or " is not the word "or" (issue #132),
    # so split there first; the remaining pieces are split as usual below.
    text = re.sub(r",\s*([A-Z]{2})\s+or\s+", r", \1; ", text)
    found = {key: label for key, label, pattern in _PATTERNS if pattern.search(text)}
    if re.search(r"\bremote\b", text, re.IGNORECASE):
        found[REMOTE[0]] = REMOTE[1]
    # Pieces that name no known city still get a place of their own ("Hyderabad", "Europe (Remote)",
    # the "Paris" in "London or Paris"), so no job disappears from the filter.
    # Split on ";", "/", "|" and " or ", remembering which separator came before each piece.
    pieces = re.split(r"(;|/|\||\s+or\s+)", text, flags=re.IGNORECASE)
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


# Countries, regions and bare codes are not useful as a "where do I want to work" city (Dec 11 UX check): the
# dropdown showed "US", "U.S.A", "United States", "IN", "DL", "North America"... They stay searchable (the search box
# looks in the location too) and old links to them still work; they're just not offered in the dropdown.
_NOT_CITIES = {
    "us", "usa", "u-s-a", "u-s", "united-states", "united-states-of-america", "north-america", "americas", "europe",
    "emea", "apac", "latam", "asia", "uk", "united-kingdom", "germany", "india", "spain", "france", "canada",
    "south-korea", "japan", "australia", "brazil", "mexico", "netherlands", "ireland", "global", "worldwide",
}
# A place that isn't one of our known cities needs this many open jobs to get its own dropdown entry, so one-off
# suburbs ("Orange", "Sandy") don't make the list 60 lines long. Remote and the known cities are always there.
DROPDOWN_MIN_JOBS = 3


def dropdown_options(options, selected=""):
    """The places worth offering in the Location dropdown, from place_options(): the known cities and Remote, other
    real places with at least DROPDOWN_MIN_JOBS open jobs, and whatever place is selected right now."""
    def keep(key, label, count):
        if key == selected or key == REMOTE[0] or key in _LABELS:
            return True
        if key in _NOT_CITIES or re.fullmatch(r"[A-Z]{2,3}|[A-Z]\.[A-Z]\.(?:[A-Z]\.?)?", label):
            return False
        return count >= DROPDOWN_MIN_JOBS
    return [option for option in options if keep(*option)]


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


# A location this short, naming at most one place and no list, is shown as written (minus "(HQ)"-style notes).
SHORT_LABEL_MAX = 30
_LIST_SEPARATOR = re.compile(r"[;/|]|\s+or\s+", re.IGNORECASE)


def _places_in_reading_order(text):
    """([place labels except Remote], is it remote?), in reading order.

    A bare code written as "state, country" ("CA, US", "DL, IN") is a region, not a city: it is left out when the text
    names another place ("CA, US / San Francisco, CA, US" -> San Francisco; "DL, IN / Delhi, IN" -> Delhi). Other bare
    codes ("SG", "SF", "NYC") still count but go after the spelled-out places, so the label leads with a readable name.
    """
    places = places_in(text)
    lowered = text.lower()
    patterns = {key: pattern for key, _, pattern in _PATTERNS}

    def position(key, label):
        match = patterns[key].search(text) if key in patterns else None  # "New-York" gets a known key, no match
        if match:
            return match.start()
        found = lowered.find(label.lower())
        return found if found >= 0 else len(text)

    def is_code(label):
        return bool(re.fullmatch(r"[A-Z]{2,3}", label))

    def is_region(label):  # "CA, US": a code at the start of a piece, followed by a comma
        return is_code(label) and bool(re.search(rf"(?:^|[;/|])\s*{label}\s*,", text))

    others = [(key, label) for key, label in places.items() if key != REMOTE[0]]
    kept = [item for item in others if not is_region(item[1])] or others
    kept.sort(key=lambda item: (is_code(item[1]), position(*item)))
    return [label for _, label in kept], REMOTE[0] in places


def short_location(location):
    """A short, clean label for a job's location on lists (issue #149). Examples:

    "New York, NY" -> unchanged · "New York, NY (HQ) (Remote)" -> "New York, NY · Remote"
    "Paris, IDF, FR / Paris, Île-de-France, FR" -> "Paris" · "San Francisco, CA, US / Remote (US)" -> "San Francisco · Remote"
    "San Francisco, CA, New York, NY, Portland, OR, or Remote within ..." -> "San Francisco + 2 more · Remote"
    """
    text = " ".join((location or "").split())
    if not text:
        return ""
    cities, remote = _places_in_reading_order(text)
    remote_note = " · Remote" if remote else ""
    if not cities:  # "Remote (US)", "Hybrid", "—": as written if short, else just "Remote"
        return text if len(text) <= SHORT_LABEL_MAX or not remote else REMOTE[1]
    if len(cities) == 1:
        plain = re.sub(r"\s*\([^)]*\)", "", text).strip(" ,")  # drop "(HQ)", "(Remote)"...
        if plain and len(plain) <= SHORT_LABEL_MAX and not _LIST_SEPARATOR.search(plain):
            return plain + ("" if re.search(r"\bremote\b", plain, re.IGNORECASE) else remote_note)
        return cities[0] + remote_note
    return f"{cities[0]} + {len(cities) - 1} more{remote_note}"
