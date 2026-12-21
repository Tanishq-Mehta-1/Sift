import json
from pathlib import Path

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


def collect(limit: int = 30, sources_path: Path = SOURCES_PATH) -> list[ArticleCandidate]:
    feed_urls = load_sources(sources_path)
    candidates = fetch_hn_candidates(limit)
    for source_url in feed_urls:
        candidates.extend(fetch_feed_candidates(source_url, limit))
    return candidates


if __name__ == "__main__":
    print(json.dumps([candidate.model_dump(mode="json") for candidate in collect()], indent=2, ensure_ascii=False))
