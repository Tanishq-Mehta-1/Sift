import json

from hn_parser import fetch_hn_candidates
from models import ArticleCandidate
from rss_parser import fetch_feed_candidates

rss_sources = [
    "https://magazine.sebastianraschka.com/feed",
    "https://spectrum.ieee.org/feeds/feed.rss",
]


def collect(limit: int = 30) -> list[ArticleCandidate]:
    candidates = fetch_hn_candidates(limit)
    for source_url in rss_sources:
        candidates.extend(fetch_feed_candidates(source_url, limit))
    return candidates


if __name__ == "__main__":
    print(json.dumps([candidate.model_dump(mode="json") for candidate in collect()], indent=2, ensure_ascii=False))
