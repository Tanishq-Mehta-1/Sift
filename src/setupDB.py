import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "seen_stories.db"


def setupDB(db_path: Path = DB_PATH) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        cursor = conn.cursor()

        cursor.execute("""
                    CREATE TABLE IF NOT EXISTS seen_stories (
                        url_key TEXT PRIMARY KEY,
                        title_key TEXT NOT NULL,
                        original_url TEXT UNIQUE,
                        first_seen DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                """)

if __name__ == "__main__":
    setupDB()
