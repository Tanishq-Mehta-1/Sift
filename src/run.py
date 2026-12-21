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
    digest_path = digest_dir / f"{(day or date.today()).isoformat()}.json"
    if digest_path.exists():
        digest = Digest.model_validate_json(digest_path.read_text(encoding="utf-8"))
        seen = [
            ArticleCandidate(title=item.title, link=item.link, image_url=item.image_url)
            for item in digest.items
        ]
        save_seen(seen, db_path)
        return digest

    taste_context = load_taste_context()
    candidates = collect()
    accepted, duplicate_skips = dedup_candidates(candidates, db_path)
    accepted, premium_skips = filter_premium(accepted)
    decisions = decide_candidates(
        accepted,
        model_id=os.getenv("OPENROUTER_MODEL") or DEFAULT_MODEL,
        taste_context=taste_context,
    )
    digest = Digest(items=[*decisions, *duplicate_skips, *premium_skips])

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

    save_seen(candidates, db_path)
    return digest


if __name__ == "__main__":
    load_dotenv(PROJECT_ROOT / ".env")
    print(run().model_dump_json(indent=2))
