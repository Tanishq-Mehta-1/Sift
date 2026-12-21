import difflib
import re
import sqlite3
import string
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from models import ArticleCandidate, DigestItem
from setup_db import DB_PATH, setup_db

TRACKING_PREFIXES = ("utm_", "mtm_", "hsa_")
TRACKING_EXACT = {
    "fbclid",
    "gclid",
    "msclkid",
    "mc_eid",
    "yclid",
    "_hsenc",
    "_hsmi",
    "igsh",
    "si",
}
SKIP_RATIO = 0.90


def normalize_url(url: str) -> str:
    parts = urlsplit(url)
    clean_query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith(TRACKING_PREFIXES)
        and key.lower() not in TRACKING_EXACT
    ]
    return urlunsplit(
        (
            parts.scheme.lower(),
            parts.netloc.lower(),
            parts.path,
            urlencode(clean_query),
            "",
        )
    )


def normalize_title(title: str) -> str:
    table = str.maketrans(string.punctuation, " " * len(string.punctuation))
    return re.sub(r"\s+", " ", title.casefold().translate(table)).strip()


def titles_match(first: str, second: str) -> bool:
    return bool(first and second) and (
        difflib.SequenceMatcher(None, first, second).ratio() >= SKIP_RATIO
    )


def add_skipped_item(
    skipped: list[DigestItem], candidate: ArticleCandidate, reason: str
) -> None:
    skipped.append(
        DigestItem(
            title=candidate.title,
            link=candidate.link,
            summary=candidate.summary,
            image_url=candidate.image_url,
            status="skip",
            skip_reason=reason,
        )
    )


def dedup_candidates(
    candidates: list[ArticleCandidate], db_path: Path = DB_PATH
) -> tuple[list[ArticleCandidate], list[DigestItem]]:
    setup_db(db_path)
    with sqlite3.connect(db_path) as conn:
        stored_urls = {
            url_key for (url_key,) in conn.execute("SELECT url_key FROM seen_stories")
        }
        recent_titles = [
            title_key
            for (title_key,) in conn.execute(
                "SELECT title_key FROM seen_stories "
                "WHERE first_seen >= datetime('now', '-7 days')"
            )
        ]

    return dedup_against(candidates, stored_urls, recent_titles)


def dedup_against(
    candidates: list[ArticleCandidate],
    stored_urls: set[str],
    recent_titles: list[str],
) -> tuple[list[ArticleCandidate], list[DigestItem]]:
    """Apply the same conservative matching to any storage backend."""
    accepted: list[ArticleCandidate] = []
    skipped: list[DigestItem] = []
    accepted_keys: list[tuple[str, str]] = []
    for candidate in candidates:
        url_key = normalize_url(candidate.link)
        title_key = normalize_title(candidate.title)
        if url_key in stored_urls or any(url_key == url for url, _ in accepted_keys):
            add_skipped_item(skipped, candidate, "duplicate url")
            continue
        if any(titles_match(title_key, title) for title in recent_titles):
            add_skipped_item(skipped, candidate, "duplicate title")
            continue
        if any(titles_match(title_key, title) for _, title in accepted_keys):
            add_skipped_item(skipped, candidate, "duplicate title")
            continue

        accepted.append(candidate)
        accepted_keys.append((url_key, title_key))
    return accepted, skipped


def save_seen(candidates: list[ArticleCandidate], db_path: Path = DB_PATH) -> None:
    setup_db(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            "INSERT OR IGNORE INTO seen_stories "
            "(url_key, title_key, original_url) VALUES (?, ?, ?)",
            (
                (
                    normalize_url(candidate.link),
                    normalize_title(candidate.title),
                    candidate.link,
                )
                for candidate in candidates
            ),
        )
