"""Conservative premium-access signals from article pages."""

import re
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from ipaddress import ip_address
from urllib.parse import urljoin, urlsplit

import requests

from models import ArticleCandidate, DigestItem

FREE_FALSE = re.compile(r'["\']isAccessibleForFree["\']\s*:\s*(?:false|["\']false["\'])', re.I)
PAID_NOTICE = re.compile(r'(?:this post is for paid subscribers|this article is for subscribers only|subscribe to continue reading)', re.I)
MAX_HTML_BYTES = 500_000


class ImageMetadata(HTMLParser):
    """Read social preview images from the article's own HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.images: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "meta":
            name = (values.get("property") or values.get("name") or values.get("itemprop") or "").lower()
            if name in {"og:image", "og:image:secure_url", "twitter:image", "image"} and values.get("content"):
                self.images.setdefault(name, values["content"])
        elif tag == "link" and "image_src" in (values.get("rel") or "").lower().split():
            if values.get("href"):
                self.images.setdefault("image_src", values["href"])


def preview_image(html: str, page_url: str) -> str | None:
    parser = ImageMetadata()
    parser.feed(html)
    for key in ("og:image:secure_url", "og:image", "twitter:image", "image", "image_src"):
        raw = parser.images.get(key)
        if not raw:
            continue
        try:
            image_url = urljoin(page_url, raw.strip())
            parts = urlsplit(image_url)
        except ValueError:
            continue
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            continue
        if parts.hostname.lower() in {"localhost", "localhost.localdomain"}:
            continue
        try:
            if not ip_address(parts.hostname).is_global:
                continue
        except ValueError:
            pass
        return image_url
    return None


def inspect_article(candidate: ArticleCandidate) -> tuple[ArticleCandidate, bool]:
    """Return page preview metadata and whether access is clearly paid."""
    try:
        with requests.get(candidate.link, timeout=8, headers={"User-Agent": "Sift/1.0"}, stream=True) as response:
            response.raise_for_status()
            content_type = response.headers.get("content-type", "").lower()
            if content_type and "html" not in content_type:
                return candidate, False
            chunks = []
            total = 0
            for chunk in response.iter_content(32_768):
                chunks.append(chunk)
                total += len(chunk)
                if total >= MAX_HTML_BYTES:
                    break
            html = b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")
        paid = bool(FREE_FALSE.search(html) or PAID_NOTICE.search(html))
        image_url = candidate.image_url or preview_image(html, candidate.link)
        return candidate.model_copy(update={"image_url": image_url}), paid
    except (requests.RequestException, ValueError):
        return candidate, False


def is_confirmed_premium(candidate: ArticleCandidate) -> bool:
    return inspect_article(candidate)[1]


def filter_premium(candidates: list[ArticleCandidate]) -> tuple[list[ArticleCandidate], list[DigestItem]]:
    with ThreadPoolExecutor(max_workers=8) as executor:
        inspected = list(executor.map(inspect_article, candidates))
    readable = [candidate for candidate, paid in inspected if not paid]
    skipped = [
        DigestItem(title=c.title, link=c.link, summary=c.summary, image_url=c.image_url,
                   status="skip", skip_reason="premium access required")
        for c, paid in inspected if paid
    ]
    return readable, skipped
