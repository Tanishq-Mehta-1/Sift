import os
import tempfile
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict

from collect import collect
from decide import decide_candidates
from dedup import dedup_candidates, save_seen
from models import ArticleCandidate, DigestItem
from premium import filter_premium
from setup_db import DB_PATH
from taste import load_taste_context

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DIGEST_DIR = PROJECT_ROOT / "data" / "digests"
DEFAULT_MODEL = "nvidia/nemotron-3.5-super-vl:free"


class Digest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[DigestItem]


def run(
    day: date | None = None,
    digest_dir: Path = DIGEST_DIR,
    db_path: Path = DB_PATH,
) -> Digest:
    """Return today's validated digest, creating it once if needed."""
    day = day or date.today()
    digest_path = digest_dir / f"{day.isoformat()}.json"
    print(f"Starting Sift digest for {day.isoformat()}.", flush=True)
    if digest_path.exists():
        print(f"Using existing digest: {digest_path}", flush=True)
        digest = Digest.model_validate_json(digest_path.read_text(encoding="utf-8"))
        seen = [
            ArticleCandidate(title=item.title, link=item.link, image_url=item.image_url)
            for item in digest.items
        ]
        print("Repairing seen-story memory...", flush=True)
        save_seen(seen, db_path)
        print("Digest ready.", flush=True)
        return digest

    print("Loading taste profile and feedback...", flush=True)
    taste_context = load_taste_context()
    candidates = collect()
    print(f"Collected {len(candidates)} candidate stories.", flush=True)

    print("Removing duplicates...", flush=True)
    accepted, duplicate_skips = dedup_candidates(candidates, db_path)
    print(
        f"Removed {len(duplicate_skips)} duplicates; {len(accepted)} candidates remain.",
        flush=True,
    )

    print("Checking articles for premium access and preview images...", flush=True)
    accepted, premium_skips = filter_premium(accepted)
    print(
        f"Skipped {len(premium_skips)} confirmed premium articles; "
        f"{len(accepted)} candidates remain.",
        flush=True,
    )

    model_id = os.getenv("OPENROUTER_MODEL") or DEFAULT_MODEL
    if accepted:
        print(f"Asking {model_id} to evaluate {len(accepted)} articles...", flush=True)
    else:
        print("No new articles to send to the model.", flush=True)
    decisions = decide_candidates(
        accepted,
        model_id=model_id,
        taste_context=taste_context,
    )
    digest = Digest(items=[*decisions, *duplicate_skips, *premium_skips])
    kept = sum(item.status == "keep" for item in digest.items)
    skipped = len(digest.items) - kept
    print(f"Decision complete: {kept} kept, {skipped} skipped.", flush=True)

    print(f"Writing digest to {digest_path}...", flush=True)
    digest_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=digest_path.parent,
            prefix=f".{digest_path.stem}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            temporary_file.write(digest.model_dump_json(indent=2))
            temporary_file.write("\n")
        os.replace(temporary_path, digest_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

    print("Saving seen-story memory...", flush=True)
    save_seen(candidates, db_path)
    print("Digest complete.", flush=True)
    return digest


if __name__ == "__main__":
    load_dotenv(PROJECT_ROOT / ".env")
    print(run().model_dump_json(indent=2))
