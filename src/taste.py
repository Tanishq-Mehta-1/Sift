"""Local reader preferences and interest feedback for future digests."""

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from dedup import normalize_url
from models import DigestItem

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TASTE_PATH = PROJECT_ROOT / "taste.md"
FEEDBACK_DB_PATH = PROJECT_ROOT / "data" / "feedback.db"
MAX_TASTE_CHARS = 4000
MAX_FEEDBACK_EXAMPLES = 12

Interest = Literal["interested", "not_interested"]


class InterestFeedback(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    link: str
    interest: Interest


class TasteContext(BaseModel):
    profile: str = ""
    feedback: list[InterestFeedback] = Field(default_factory=list)


def read_taste(path: Path = TASTE_PATH) -> str:
    if not path.exists():
        return ""
    profile = path.read_text(encoding="utf-8").strip()
    if len(profile) > MAX_TASTE_CHARS:
        raise ValueError(f"{path} exceeds {MAX_TASTE_CHARS} characters")
    return profile


def setup_feedback(db_path: Path = FEEDBACK_DB_PATH) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS interest_feedback ("
            "url_key TEXT PRIMARY KEY, "
            "title TEXT NOT NULL, "
            "original_url TEXT NOT NULL, "
            "interest TEXT NOT NULL CHECK(interest IN ('interested', 'not_interested')), "
            "updated_at TEXT NOT NULL)"
        )


def record_feedback(
    item: DigestItem,
    interest: Interest,
    db_path: Path = FEEDBACK_DB_PATH,
) -> None:
    """Save or replace the reader's latest choice for a digest item."""
    feedback = InterestFeedback(title=item.title, link=item.link, interest=interest)
    setup_feedback(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO interest_feedback "
            "(url_key, title, original_url, interest, updated_at) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(url_key) DO UPDATE SET "
            "title=excluded.title, original_url=excluded.original_url, "
            "interest=excluded.interest, updated_at=excluded.updated_at",
            (
                normalize_url(feedback.link),
                feedback.title,
                feedback.link,
                feedback.interest,
                datetime.now(timezone.utc).isoformat(timespec="microseconds"),
            ),
        )


def load_feedback(
    db_path: Path = FEEDBACK_DB_PATH,
    limit: int = MAX_FEEDBACK_EXAMPLES,
) -> list[InterestFeedback]:
    if limit < 0:
        raise ValueError("limit must be non-negative")
    if not db_path.exists():
        return []
    setup_feedback(db_path)
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT title, original_url, interest FROM interest_feedback "
            "ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [InterestFeedback(title=title, link=link, interest=interest) for title, link, interest in rows]


def load_taste_context(
    taste_path: Path = TASTE_PATH,
    feedback_db_path: Path = FEEDBACK_DB_PATH,
) -> TasteContext:
    return TasteContext(
        profile=read_taste(taste_path),
        feedback=load_feedback(feedback_db_path),
    )
