"""Make job descriptions from Greenhouse, Lever and Ashby safe to show on our pages.

The boards send descriptions as HTML written by each company. We never show that HTML as it is: we read it with
Python's own HTML reader and write it back out keeping only a short list of harmless tags (paragraphs, headings,
bullet lists, bold and italic). Every attribute is dropped (so no links, styles, `onclick=` or images), everything
inside <script>, <style> and similar tags is thrown away, and all text is escaped. So nothing in a description can
run code or change our page, whatever a company (or someone who hacked its job board) writes.

`clean_html(raw)` gives the safe HTML we store and show; `to_text(cleaned)` gives plain text for the AI summary.
"""

import html
import re
from html.parser import HTMLParser

# Tag in the description -> tag we write out. Anything not listed is dropped (its text is kept).
KEEP = {
    "p": "p", "div": "p", "section": "p",
    "br": "br",
    "ul": "ul", "ol": "ol", "li": "li",
    "strong": "strong", "b": "strong",
    "em": "em", "i": "em",
    "h1": "h3", "h2": "h3", "h3": "h3", "h4": "h4", "h5": "h4", "h6": "h4",
}
# Everything inside these is thrown away, text included.
DROP_CONTENT = {"script", "style", "iframe", "object", "embed", "noscript", "template", "svg", "math", "head", "title"}
BLOCK = {"p", "ul", "ol", "li", "h3", "h4"}
VOID = {"br"}
MAX_CHARS = 60_000  # a long job description is ~10 000 characters


class _Cleaner(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.open = []          # tags we have written out and not closed yet
        self.skip_depth = 0     # > 0 while inside <script> and friends

    def handle_starttag(self, tag, attrs):
        if tag in DROP_CONTENT:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        mapped = KEEP.get(tag)
        if not mapped:
            return
        if mapped in VOID:
            self.out.append("<br>")
            return
        if mapped in ("p", "ul", "ol", "h3", "h4") and "p" in self.open:  # blocks never sit inside a paragraph
            self._close_until("p")
        self.out.append(f"<{mapped}>")
        self.open.append(mapped)

    def handle_startendtag(self, tag, attrs):
        if KEEP.get(tag) == "br" and not self.skip_depth:
            self.out.append("<br>")

    def handle_endtag(self, tag):
        if tag in DROP_CONTENT:
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        if self.skip_depth:
            return
        mapped = KEEP.get(tag)
        if mapped and mapped not in VOID and mapped in self.open:
            self._close_until(mapped)

    def handle_data(self, data):
        if not self.skip_depth:
            self.out.append(html.escape(data, quote=False))

    def _close_until(self, tag):
        while self.open:
            last = self.open.pop()
            self.out.append(f"</{last}>")
            if last == tag:
                return

    def result(self):
        while self.open:
            self.out.append(f"</{self.open.pop()}>")
        return "".join(self.out)


def clean_html(raw):
    """Safe HTML for a job description ('' if there is nothing useful)."""
    raw = str(raw or "")[:MAX_CHARS]
    if "&lt;" in raw and "<" not in raw:
        raw = html.unescape(raw)  # Greenhouse sends its HTML escaped ("&lt;p&gt;…")
    cleaner = _Cleaner()
    try:
        cleaner.feed(raw)
        cleaner.close()
    except Exception:  # a broken description should never break an import
        return ""
    out = cleaner.result()
    out = re.sub(r"<(p|li|h3|h4|strong|em)>\s*</\1>", "", out)  # empty tags left by stripped content
    out = re.sub(r"(<br>\s*){3,}", "<br><br>", out)
    return out.strip() if re.sub(r"<[^>]+>", "", out).strip() else ""


def to_text(cleaned, limit=12_000):
    """Plain text of a cleaned description (block tags become line breaks), for the AI."""
    text = re.sub(r"</?(p|ul|ol|h3|h4)>|<br>", "\n", cleaned or "")
    text = re.sub(r"<li>", "\n- ", text)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    return text[:limit]
