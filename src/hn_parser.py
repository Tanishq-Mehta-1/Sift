from concurrent.futures import ThreadPoolExecutor

from models import ArticleCandidate
import requests
import sys

base_url = "https://hacker-news.firebaseio.com/v0"


def fetch_item(id: int) -> ArticleCandidate | None:
    try:
        res = requests.get(f"{base_url}/item/{id}.json", timeout=10)
        res.raise_for_status()

        data = res.json()
        if (
            not data
            or data.get("dead")
            or data.get("deleted")
            or data.get("type") != "story"
        ):
            return None      

        discussion_url = f"https://news.ycombinator.com/item?id={id}"
        return ArticleCandidate(
            title=data["title"],
            link=data.get("url") or discussion_url,
        )

    except Exception as e:
        print(f"Error processing id [{id}]: {str(e)}", file=sys.stderr)
        return None


def fetch_hn_candidates(limit: int = 30) -> list[ArticleCandidate]:
    response = requests.get(f"{base_url}/topstories.json", timeout=10)
    response.raise_for_status()

    top_ids = response.json()[:limit]

    # start n threads
    with ThreadPoolExecutor(max_workers=10) as executor:
        return list(
            filter(lambda x: x is not None, list(executor.map(fetch_item, top_ids)))
        )
