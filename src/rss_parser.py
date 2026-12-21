import feedparser
from models import ArticleCandidate
from trafilatura import extract, fetch_url

import html
import re
from html.parser import HTMLParser


class _HTMLStripper(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def strip_html(raw_html: str, summary_type: str) -> str:
    if not raw_html:
        return ""

    text = ""
    if summary_type == "text/html":
        stripper = _HTMLStripper()
        stripper.feed(raw_html)
        text = html.unescape(" ".join(stripper.parts))
    else:
        text = html.unescape(raw_html)

    return re.sub(r"\s+", " ", text).strip()


def fetch_body(url: str) -> str | None:
    data = fetch_url(url)
    return extract(data) if data else None


def fetch_image_url(entry):

    for media in entry.get("media_content") or []:
        if media.get("medium") == "image" or str(media.get("type", "")).startswith(
            "image/"
        ):
            if media.get("url"):
                return media["url"]

    for thumb in entry.get("media_thumbnail") or []:
        if thumb.get("url"):
            return thumb["url"]

    # 2. <enclosure>
    for enc in entry.get("enclosures") or []:
        if str(enc.get("type", "")).startswith("image/") and enc.get("href"):
            return enc["href"]

    # 3. Fallback: first <img> in summary/content HTML
    html = entry.get("summary") or ""
    if entry.get("content"):
        html = entry["content"][0].get("value") or html

    match = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', html, re.I)
    return match.group(1) if match else None


def fetch_feed_candidates(feed_url: str, limit: int = 30) -> list[ArticleCandidate]:

    feed = feedparser.parse(feed_url)
    status = feed.get("status")
    if isinstance(status, int) and status >= 400:
        raise RuntimeError(f"Feed {feed_url} returned HTTP {status}")
    entries = feed.get("items") or []
    if feed.get("bozo") and not entries:
        raise ValueError(f"Could not parse feed {feed_url}: {feed.get('bozo_exception')}")
    req = entries[:limit]

    candidates = []
    for entry in req:
        title = entry.get("title")
        link = entry.get("link")
        if not title or not link:
            continue

        summary_detail = entry.get("summary_detail") or {}
        desc = strip_html(
            entry.get("summary", ""),
            summary_detail.get("type", "text/plain"),
        )
        image_url = fetch_image_url(entry)

        if len(desc) < 250:
            try:
                extracted = fetch_body(link)
            except Exception:
                extracted = None
            if extracted:
                desc = extracted

        candidates.append(
            ArticleCandidate(
                title=title,
                link=link,
                summary=desc,
                image_url=image_url,
            )
        )

    return candidates
