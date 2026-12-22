"""Scheduled Postgres-backed digest job and one-time local-data import."""

import argparse
import json
import os
import sqlite3
from datetime import date
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb
from dotenv import load_dotenv

from collect import collect, load_sources, validate_sources
from decide import decide_candidates, read_prompt
from dedup import dedup_against, normalize_title, normalize_url
from models import ArticleCandidate
from premium import filter_premium
from run import DEFAULT_MODEL, DIGEST_DIR, Digest, PROJECT_ROOT
from setup_db import DB_PATH
from taste import FEEDBACK_DB_PATH, MAX_FEEDBACK_EXAMPLES, MAX_TASTE_CHARS, TasteContext, InterestFeedback, TASTE_PATH

SCHEMA = PROJECT_ROOT / "db" / "schema.sql"
LOCK_ID = 53494654


def connect() -> psycopg.Connection:
    url = os.getenv("DATABASE_URL")
    if not url:
        raise ValueError("DATABASE_URL is required")
    conn = psycopg.connect(url)
    conn.execute("SET search_path TO sift, public")
    conn.commit()
    return conn


def setup(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA.read_text(encoding="utf-8"))
    conn.commit()


def save_seen(conn: psycopg.Connection, candidates: list[ArticleCandidate]) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO seen_stories (url_key, title_key, original_url) "
            "VALUES (%s, %s, %s) ON CONFLICT (url_key) DO NOTHING",
            [(normalize_url(c.link), normalize_title(c.title), c.link) for c in candidates],
        )


def load_taste(conn: psycopg.Connection) -> TasteContext:
    row = conn.execute("SELECT value FROM settings WHERE key = 'taste'").fetchone()
    rows = conn.execute(
        "SELECT title, original_url, interest FROM interest_feedback "
        "ORDER BY updated_at DESC LIMIT %s", (MAX_FEEDBACK_EXAMPLES,)
    ).fetchall()
    return TasteContext(
        profile=row[0] if row else "",
        feedback=[InterestFeedback(title=t, link=u, interest=i) for t, u, i in rows],
    )


def load_prompt(conn: psycopg.Connection) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key = 'prompt'").fetchone()
    return row[0] if row else read_prompt()


def load_sources_from_db(conn: psycopg.Connection) -> list[str]:
    row = conn.execute("SELECT value FROM settings WHERE key = 'sources'").fetchone()
    if not row:
        return load_sources()
    sources = json.loads(row[0])
    if not isinstance(sources, list) or not all(isinstance(url, str) for url in sources):
        raise ValueError("Stored sources must be a list of feed URLs")
    return validate_sources(sources)


def run(day: date | None = None) -> Digest:
    day = day or date.today()
    with connect() as conn:
        locked = conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_ID,)).fetchone()[0]
        if not locked:
            raise RuntimeError("Another digest job is already running")
        try:
            row = conn.execute("SELECT payload FROM digests WHERE day = %s", (day,)).fetchone()
            if row:
                digest = Digest.model_validate(row[0])
                save_seen(conn, [ArticleCandidate(title=i.title, link=i.link) for i in digest.items])
                conn.commit()
                return digest

            taste = load_taste(conn)
            system_prompt = load_prompt(conn)
            feed_urls = load_sources_from_db(conn)
            urls = {r[0] for r in conn.execute("SELECT url_key FROM seen_stories")}
            titles = [r[0] for r in conn.execute(
                "SELECT title_key FROM seen_stories WHERE first_seen >= now() - interval '7 days'"
            )]
            conn.commit()
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_ID,))
            conn.commit()

    candidates = collect(feed_urls=feed_urls)
    accepted, duplicate_skips = dedup_against(candidates, urls, titles)
    accepted, premium_skips = filter_premium(accepted)
    decisions = decide_candidates(
        accepted,
        model_id=os.getenv("OPENROUTER_MODEL") or DEFAULT_MODEL,
        taste_context=taste,
        system_prompt=system_prompt,
    )
    digest = Digest(items=[*decisions, *duplicate_skips, *premium_skips])

    with connect() as conn:
        locked = conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_ID,)).fetchone()[0]
        if not locked:
            row = conn.execute("SELECT payload FROM digests WHERE day = %s", (day,)).fetchone()
            if row:
                return Digest.model_validate(row[0])
            raise RuntimeError("Another digest job is already running")
        try:
            row = conn.execute("SELECT payload FROM digests WHERE day = %s", (day,)).fetchone()
            if row:
                return Digest.model_validate(row[0])
            conn.execute(
                "INSERT INTO digests (day, payload) VALUES (%s, %s) "
                "ON CONFLICT (day) DO NOTHING",
                (day, Jsonb(digest.model_dump(mode="json"))),
            )
            save_seen(conn, candidates)
            conn.commit()
            return digest
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_ID,))
            conn.commit()


def cleanup() -> None:
    """Bound routine storage; stars and preferences survive indefinitely."""
    with connect() as conn:
        conn.execute("DELETE FROM digests WHERE day < current_date - 90")
        conn.execute("DELETE FROM seen_stories WHERE first_seen < now() - interval '90 days'")


def migrate() -> None:
    """Import existing ignored local data once; safe to retry."""
    with connect() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES ('prompt', %s) "
            "ON CONFLICT (key) DO NOTHING", (read_prompt(),)
        )
        conn.execute(
            "INSERT INTO settings (key, value) VALUES ('sources', %s) "
            "ON CONFLICT (key) DO NOTHING", (json.dumps(load_sources()),)
        )
        for path in sorted(DIGEST_DIR.glob("????-??-??.json")):
            digest = Digest.model_validate_json(path.read_text(encoding="utf-8"))
            conn.execute(
                "INSERT INTO digests (day, payload) VALUES (%s, %s) "
                "ON CONFLICT (day) DO NOTHING",
                (date.fromisoformat(path.stem), Jsonb(digest.model_dump(mode="json"))),
            )
            save_seen(conn, [ArticleCandidate(title=i.title, link=i.link) for i in digest.items])
        if DB_PATH.exists():
            with sqlite3.connect(DB_PATH) as local:
                rows = local.execute(
                    "SELECT url_key, title_key, original_url, first_seen FROM seen_stories"
                ).fetchall()
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO seen_stories (url_key, title_key, original_url, first_seen) "
                    "VALUES (%s, %s, %s, %s) ON CONFLICT (url_key) DO NOTHING",
                    rows,
                )
        if TASTE_PATH.exists():
            profile = TASTE_PATH.read_text(encoding="utf-8").strip()
            if len(profile) > MAX_TASTE_CHARS:
                raise ValueError("taste.md exceeds length limit")
            conn.execute(
                "INSERT INTO settings (key, value) VALUES ('taste', %s) "
                "ON CONFLICT (key) DO NOTHING", (profile,)
            )
        if FEEDBACK_DB_PATH.exists():
            with sqlite3.connect(FEEDBACK_DB_PATH) as local:
                rows = local.execute(
                    "SELECT url_key, title, original_url, interest, updated_at FROM interest_feedback"
                ).fetchall()
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO interest_feedback "
                    "(url_key, title, original_url, interest, updated_at) "
                    "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (url_key) DO NOTHING",
                    rows,
                )


if __name__ == "__main__":
    load_dotenv(PROJECT_ROOT / ".env")
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("setup", "run", "cleanup", "migrate"))
    args = parser.parse_args()
    if args.command == "setup":
        with connect() as connection:
            setup(connection)
            connection.execute(
                "INSERT INTO settings (key, value) VALUES ('prompt', %s) "
                "ON CONFLICT (key) DO NOTHING", (read_prompt(),)
            )
    elif args.command == "run":
        digest = run()
        print(json.dumps({"items": len(digest.items), "day": date.today().isoformat()}))
    elif args.command == "cleanup":
        cleanup()
    else:
        migrate()
