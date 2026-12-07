"""House colours (issue #73): pick each company's light tint from its logo, like an eyedropper.

How it works, in plain words:
1. Download the logo image (the same address the site shows, see Company.logo_src). Small and quick, with a time limit.
2. Look at its pixels, ignoring see-through, near-white and near-black ones (backgrounds and outlines).
3. If enough pixels are colourful, take the most common colour family (hue); otherwise the logo is black/grey,
   so the tint is a near-neutral grey with a hint of the logo's own colour.
4. Turn that colour into a very light, soft tint (about 94% lightness), so black text on top stays easy to read
   (contrast of at least 4.5 to 1, checked below).

Nothing here uses AI: it measures the pixels, so the answer is free and the same every time.
"""

import colorsys
import io
import logging
from collections import Counter
from urllib.request import Request

logger = logging.getLogger(__name__)

FALLBACK_TINT = "#F4F6F9"  # neutral grey: used when there is no tint (design handoff README)
INK = "#0B0D10"            # text colour that must stay readable on every tint
MIN_CONTRAST = 4.5
TINT_LIGHTNESS = 0.94
MAX_IMAGE_BYTES = 1_000_000
MIN_LOGO_PX = 32           # Google's placeholder globe for unknown sites is 16px: that's not a logo
MAX_LOGO_PX = 4096         # bigger isn't a logo; refusing it keeps memory use small on Render's free plan


class TintError(Exception):
    """The logo couldn't be downloaded or read."""


def fetch_image(url, timeout=5):
    """Download an image's bytes. Tests replace this function, so they never touch the internet."""
    from django.conf import settings

    if getattr(settings, "TESTING", False):  # safety net: a test that forgot to mock this fails instead of downloading
        raise TintError("downloads are switched off during tests")
    from .job_boards import PrivateAddress
    from .job_boards import urlopen as public_urlopen  # refuses private addresses, redirects included

    request = Request(url, headers={"User-Agent": "prospect-tint-picker/1.0"})
    try:
        response = public_urlopen(request, timeout=timeout)
    except PrivateAddress as error:  # logo addresses can come from outside data (YC)
        raise TintError(str(error)) from error
    with response:
        data = response.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise TintError("image too large")
    return data


def hex_to_rgb(value):
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def rgb_to_hex(rgb):
    return "#" + "".join(f"{round(c):02X}" for c in rgb)


def _luminance(rgb):
    def channel(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(hex_a, hex_b):
    """WCAG contrast ratio between two colours, from 1 (same) to 21 (black on white)."""
    a, b = sorted((_luminance(hex_to_rgb(hex_a)), _luminance(hex_to_rgb(hex_b))), reverse=True)
    return (a + 0.05) / (b + 0.05)


def tint_from_image_bytes(data):
    """The light tint for a logo image, as "#RRGGBB". Raises TintError if it isn't a usable logo."""
    from PIL import Image, UnidentifiedImageError  # imported here so the rest of the app doesn't need Pillow loaded

    try:
        image = Image.open(io.BytesIO(data))  # reads only the header: the size is known before any pixels are decoded
    except Exception as error:  # incl. UnidentifiedImageError and Pillow's DecompressionBombError
        raise TintError(f"not an image ({type(error).__name__})") from error
    # Refuse giant images before decoding them: a tiny file can unpack into gigabytes and crash the server.
    if max(image.size) > MAX_LOGO_PX or image.size[0] * image.size[1] > MAX_LOGO_PX * MAX_LOGO_PX:
        raise TintError("image too large to be a logo")
    if min(image.size) < MIN_LOGO_PX:
        raise TintError("image too small to be a logo")
    try:
        image.load()
    except Exception as error:  # a broken or truncated file: never let it stop the other companies
        raise TintError(f"unreadable image ({type(error).__name__})") from error

    image = image.convert("RGBA")
    image.thumbnail((64, 64))  # 4,096 pixels is plenty to judge colour, and fast

    colourful = Counter()        # hue family (36 buckets of 10 degrees) -> how many pixels
    colourful_rgb = {}           # hue family -> summed colours, to average later
    neutral_rgb = [0, 0, 0, 0]   # summed colours of mid-tone grey pixels (+ count)
    opaque = 0
    for r, g, b, a in image.getdata():
        if a < 128:
            continue  # see-through
        opaque += 1
        h, light, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
        if light > 0.93 or light < 0.07:
            continue  # white background or black outline
        if s >= 0.25 and 0.12 <= light <= 0.88:
            bucket = int(h * 36) % 36
            colourful[bucket] += 1
            total = colourful_rgb.setdefault(bucket, [0, 0, 0])
            total[0] += r; total[1] += g; total[2] += b
        else:
            neutral_rgb[0] += r; neutral_rgb[1] += g; neutral_rgb[2] += b; neutral_rgb[3] += 1
    if not opaque:
        raise TintError("image is empty or fully see-through")

    if colourful and sum(colourful.values()) >= 0.05 * opaque:
        bucket, count = colourful.most_common(1)[0]
        r, g, b = (c / count for c in colourful_rgb[bucket])
        h, _, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
        saturation = min(max(s, 0.6), 0.85)  # soft but clearly coloured, like the design samples (#FDEDE6, #E6EFFC)
    elif neutral_rgb[3]:
        r, g, b = (c / neutral_rgb[3] for c in neutral_rgb[:3])
        h, _, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
        saturation = min(s, 0.3)  # a black or grey logo gets an almost-grey tint (like #E8EDF3)
    else:
        h, saturation = 0, 0  # only black and white pixels: plain light grey

    tint = rgb_to_hex(c * 255 for c in colorsys.hls_to_rgb(h, TINT_LIGHTNESS, saturation))
    if contrast_ratio(tint, INK) < MIN_CONTRAST:  # can't happen at 94% lightness, but never risk unreadable text
        return FALLBACK_TINT
    return tint


def pick_tint(company):
    """Download the company's logo and return its tint. Raises TintError if there's no usable logo."""
    if not company.logo_src:
        raise TintError("no logo or website")
    try:
        data = fetch_image(company.logo_src)
    except TintError:
        raise
    except Exception as error:  # network down, timeout, 404...: one company's problem never stops the others
        raise TintError(f"download failed ({type(error).__name__})") from error
    try:
        return tint_from_image_bytes(data)
    except TintError:
        raise
    except Exception as error:  # anything unexpected while reading pixels: skip this company, keep going
        raise TintError(f"could not read the logo ({type(error).__name__})") from error
