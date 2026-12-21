CREATE SCHEMA IF NOT EXISTS sift;

CREATE TABLE IF NOT EXISTS sift.digests (
    day date PRIMARY KEY,
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sift.seen_stories (
    url_key text PRIMARY KEY,
    title_key text NOT NULL,
    original_url text NOT NULL,
    first_seen timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS seen_stories_recent_idx ON sift.seen_stories (first_seen DESC);

CREATE TABLE IF NOT EXISTS sift.interest_feedback (
    url_key text PRIMARY KEY,
    title text NOT NULL,
    original_url text NOT NULL,
    interest text NOT NULL CHECK (interest IN ('interested', 'not_interested')),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sift.stars (
    url_key text PRIMARY KEY,
    item jsonb NOT NULL,
    starred_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sift.settings (
    key text PRIMARY KEY,
    value text NOT NULL
);
