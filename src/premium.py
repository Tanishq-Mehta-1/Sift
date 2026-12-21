"""Conservative premium-access signals from article pages."""

import re
from concurrent.futures import ThreadPoolExecutor

import requests

from models import ArticleCandidate, DigestItem

FREE_FALSE = re.compile(r'["\']isAccessibleForFree["\']\s*:\s*(?:false|["\']false["\'])', re.I)
PAID_NOTICE = re.compile(r'(?:this post is for paid subscribers|this article is for subscribers only|subscribe to continue reading)', re.I)
MAX_HTML_BYTES = 500_000


def is_confirmed_premium(candidate: ArticleCandidate) -> bool:
    try:
        with requests.get(candidate.link, timeout=8, headers={"User-Agent": "Sift/1.0"}, stream=True) as response:
            response.raise_for_status()
            if "html" not in response.headers.get("content-type", "").lower():
                return False
            chunks = []
            total = 0
            for chunk in response.iter_content(32_768):
                chunks.append(chunk)
                total += len(chunk)
                if total >= MAX_HTML_BYTES:
                    break
            html = b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")
        return bool(FREE_FALSE.search(html) or PAID_NOTICE.search(html))
    except requests.RequestException:
        return False


def filter_premium(candidates: list[ArticleCandidate]) -> tuple[list[ArticleCandidate], list[DigestItem]]:
    with ThreadPoolExecutor(max_workers=8) as executor:
        locked = list(executor.map(is_confirmed_premium, candidates))
    readable = [candidate for candidate, paid in zip(candidates, locked) if not paid]
    skipped = [
        DigestItem(title=c.title, link=c.link, summary=c.summary, image_url=c.image_url,
                   status="skip", skip_reason="premium access required")
        for c, paid in zip(candidates, locked) if paid
    ]
    return readable, skipped
