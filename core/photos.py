"""The photo at the top of every page (issue #92): which photos we have, and which page shows which one.

Every page opens with a photo band and a white sheet rising over it, like the Jobs page. Home has its own big hero
(templates/core/home.html) and the A/B test page /26fd193 has its own layout, so neither is listed here.

To add a photo (see "Photo rules" in design/design_handoff_prospect_redesign/README.md):
  1. Put two WebP files in static/img/: the full photo (about 2400px wide) and a 1200px-wide copy for phones.
  2. Add one entry to PHOTOS below, with the photographer's credit from Unsplash.
  3. Point pages at it in PAGE_PHOTOS (by the page's URL name, as in config/urls.py and each app's urls.py).
"""

# Photo key -> files (in static/), alt text for screen readers, the credit line, and how to frame it.
#   position: which part of the photo stays visible when the band crops it (CSS object-position).
#   color: shown while the photo loads, close to the photo's main colour.
PHOTOS = {
    "new-york": {
        "file": "img/jobs-new-york.webp",
        "file_small": "img/jobs-new-york-1200.webp",
        "alt": "New York City skyline at golden hour",
        "title": "New York City skyline from Hoboken",
        "credit_name": "Mike Chavarri",
        "credit_url": "https://unsplash.com/@mikechv",
        "photo_url": "https://unsplash.com/photos/new-york-city-skyline-from-hoboken-kZokA2VTKn4",
        "position": "center 55%",
        "color": "#7F95B0",
    },
    "golden-gate": {
        "file": "img/home-golden-gate.webp",
        "file_small": "img/home-golden-gate-1200.webp",
        "alt": "Golden Gate Bridge and the San Francisco Bay",
        "title": "Golden Gate Bridge and the Bay",
        "credit_name": "Maarten van den Heuvel",
        "credit_url": "https://unsplash.com/@mvdheuvel",
        "photo_url": "https://unsplash.com/photos/golden-gate-bridge-during-daytime-gZXx8lKAb7Y",
        "position": "center 50%",
        "color": "#B9A58A",
    },
}

# Page (URL name) -> photo key. Every page uses New York; the Golden Gate is kept for the Home hero only (Benjamin, Dec 8),
# so Home stays unique. To give a page its own photo later, add it to PHOTOS and point that page at it here.
PAGE_PHOTOS = {
    "jobs:list": "new-york",
    "jobs:detail": "new-york",
    "jobs:company_list": "new-york",
    "jobs:company_detail": "new-york",
    "recommendations:list": "new-york",
    "tracker:list": "new-york",
    "profiles:edit": "new-york",
    "login": "new-york",
    "signup": "new-york",
    "password_reset": "new-york",
    "password_reset_done": "new-york",
    "password_reset_confirm": "new-york",
    "password_reset_complete": "new-york",
}


def photo_for(view_name):
    """The photo (a dict from PHOTOS, plus its "key") for a page's URL name, or None if the page has no photo band."""
    key = PAGE_PHOTOS.get(view_name)
    return {"key": key, **PHOTOS[key]} if key else None
