import json
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, HttpUrl, field_validator

from hn_parser import fetch_hn_candidates
from models import ArticleCandidate
from rss_parser import fetch_feed_candidates

SOURCES_PATH = Path(__file__).resolve().parent.parent / "sources.json"


class SourceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feeds: list[HttpUrl]

    @field_validator("feeds")
    @classmethod
    def unique_feeds(cls, feeds: list[HttpUrl]) -> list[HttpUrl]:
        if len({str(url) for url in feeds}) != len(feeds):
            raise ValueError("feed URLs must be unique")
        return feeds


def load_sources(path: Path = SOURCES_PATH) -> list[str]:
    config = SourceConfig.model_validate_json(path.read_text(encoding="utf-8"))
    return [str(url) for url in config.feeds]


def validate_sources(feed_urls: list[str]) -> list[str]:
    config = SourceConfig(feeds=feed_urls)
    return [str(url) for url in config.feeds]


def collect(
    limit: int = 30,
    sources_path: Path = SOURCES_PATH,
    *,
    feed_urls: list[str] | None = None,
) -> list[ArticleCandidate]:
    feed_urls = load_sources(sources_path) if feed_urls is None else validate_sources(feed_urls)
    print("Fetching Hacker News top stories...", flush=True)
    candidates = fetch_hn_candidates(limit)
    print(f"Fetched {len(candidates)} Hacker News stories.", flush=True)
    for source_url in feed_urls:
        source_name = urlsplit(source_url).hostname or source_url
        print(f"Fetching RSS/Atom feed from {source_name}...", flush=True)
        feed_candidates = fetch_feed_candidates(source_url, limit)
        print(f"Fetched {len(feed_candidates)} stories from {source_name}.", flush=True)
        candidates.extend(feed_candidates)
    return candidates


if __name__ == "__main__":
    print(json.dumps([candidate.model_dump(mode="json") for candidate in collect()], indent=2, ensure_ascii=False))
