from HN import fetch_hn_candidates
from Rss_parser import fetch_feed_candidates
import json

rss_sources = [
    "https://magazine.sebastianraschka.com/feed",
    "https://spectrum.ieee.org/feeds/feed.rss",
]


def collect(limit: int = 30) -> list[dict[str, object]]:

    # fetch lists from all sources
    candidates = fetch_hn_candidates(limit)

    for source_url in rss_sources:
        candidates.extend(fetch_feed_candidates(source_url, limit))

    return [x.model_dump(mode="json") for x in candidates]

if __name__ == "__main__":
    print(json.dumps(collect(), indent=2, ensure_ascii=False))
