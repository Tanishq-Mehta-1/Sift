from concurrent.futures import ThreadPoolExecutor

import requests

from models import ArticleCandidate

BASE_URL = "https://hacker-news.firebaseio.com/v0"


def fetch_item(story_id: int) -> ArticleCandidate | None:
    try:
        response = requests.get(f"{BASE_URL}/item/{story_id}.json", timeout=10)
        response.raise_for_status()

        data = response.json()
        if (
            not data
            or data.get("dead")
            or data.get("deleted")
            or data.get("type") != "story"
        ):
            return None

        discussion_url = f"https://news.ycombinator.com/item?id={story_id}"
        return ArticleCandidate(
            title=data["title"],
            link=data.get("url") or discussion_url,
        )

    except Exception as exc:
        print(f"Error processing story {story_id}: {exc}")
        return None


def fetch_hn_candidates(limit: int = 30) -> list[ArticleCandidate]:
    response = requests.get(f"{BASE_URL}/topstories.json", timeout=10)
    response.raise_for_status()

    top_ids = response.json()[:limit]

    with ThreadPoolExecutor(max_workers=10) as executor:
        return [item for item in executor.map(fetch_item, top_ids) if item is not None]
