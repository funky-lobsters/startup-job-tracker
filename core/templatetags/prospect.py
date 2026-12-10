"""Template helpers for the Prospect design (issue #70). Use with {% load prospect %}."""

from django import template
from django.utils import timezone
from django.utils.html import format_html

from jobs.locations import short_location as _short_location

register = template.Library()

# Simple 24x24 line icons, from the design handoff (design/design_handoff_prospect_redesign, `ic` and `navDef`).
ICONS = {
    "home": "M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z",
    "jobs": "M3 7h18v13H3zM8 7V4h8v3",
    "companies": "M4 21V3h11v18M15 9h5v12M8 7h3M8 11h3M8 15h3M2 21h20",
    "for_you": "M12 3l2.6 5.6 6.1.7-4.5 4.2 1.2 6L12 16.6 6.6 19.5l1.2-6L3.3 9.3l6.1-.7z",
    "tracker": "M6 3h12v18l-6-4-6 4z",  # Saved jobs: the same bookmark as the Save button
    "search": "M11 4a7 7 0 1 0 0 14a7 7 0 1 0 0-14zM16.5 16.5L21 21",
    "save": "M6 3h12v18l-6-4-6 4z",
    "out": "M7 17L17 7M8 7h9v9",
    "chevron": "M9 6l6 6-6 6",
    "check": "M5 12l5 5L20 7",
    "pin": "M12 21s-7-6.2-7-11a7 7 0 1 1 14 0c0 4.8-7 11-7 11zM12 12.5a2.5 2.5 0 1 0 0-5a2.5 2.5 0 0 0 0 5z",
    "edit": "M4 20h4L19 9l-4-4L4 16zM14 6l4 4",
    "profile": "M12 12a4 4 0 1 0 0-8a4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0",
    "logout": "M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10",
}


@register.filter
def short_location(location):
    """A job's location, short and clean for lists: "San Francisco + 2 more · Remote" (issue #149, jobs/locations.py).
    Display only, so an unexpected location can never break a page: it is then shown as written."""
    try:
        return _short_location(location)
    except Exception:
        return location or ""


@register.filter
def posted_ago(day, today=None):
    """A posting date in plain words: "today", "yesterday", "3 days ago", "2 weeks ago", or "Oct 3" if older."""

    if not day:
        return ""
    today = today or timezone.localdate()
    days = (today - day).days
    if days <= 0:
        return "today"
    if days == 1:
        return "yesterday"
    if days < 7:
        return f"{days} days ago"
    if days < 28:
        weeks = days // 7
        return "1 week ago" if weeks == 1 else f"{weeks} weeks ago"
    return f"{day:%b} {day.day}" if day.year == today.year else f"{day:%b} {day.day}, {day.year}"


@register.simple_tag
def icon(name, size=20, filled=False):
    """An inline SVG icon that takes the colour of the text around it. Decorative: screen readers skip it."""
    return format_html(
        '<svg class="icon" width="{0}" height="{0}" viewBox="0 0 24 24" fill="{2}" stroke="currentColor" '
        'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">'
        '<path d="{1}"></path></svg>',
        size,
        ICONS[name],
        "currentColor" if filled else "none",
    )


@register.filter
def clean_description(value):
    """A job description as safe HTML: cleaned again on the way out (jobs/html_clean.py), whatever is stored."""
    from django.utils.safestring import mark_safe

    from jobs.html_clean import clean_html

    return mark_safe(clean_html(value))


@register.simple_tag(takes_context=True)
def saved_jobs_count(context):
    """How many jobs the logged-in user saved, for the badge on the "Saved jobs" menu item.
    Use: {% saved_jobs_count as saved_count %}. Logged out: 0, without asking the database.
    Reuses what the page already loaded (`saved_jobs_total` from the Saved jobs page, or `saved_job_ids` for the Save
    buttons, which holds all of the user's saved jobs); otherwise one COUNT query, at most once per page."""
    user = context.get("user")
    if user is None or not user.is_authenticated:
        return 0
    if "saved_jobs_total" in context:
        return context["saved_jobs_total"]
    if context.get("saved_job_ids") is not None:
        return len(context["saved_job_ids"])
    request = context.get("request")
    count = getattr(request, "_saved_jobs_count", None)
    if count is None:
        from tracker.models import SavedJob

        count = SavedJob.objects.filter(user=user).count()
        if request is not None:
            request._saved_jobs_count = count
    return count
