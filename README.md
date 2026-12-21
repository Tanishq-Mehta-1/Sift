# Sift

A single-reader tech news digest. Python collects Hacker News and configured RSS/Atom feeds, removes repeat stories, filters confirmed premium posts, and asks a free OpenRouter model which stories are worth keeping. The web interface shows the digest, stars, taste profile, and interest feedback.

## Local run

1. Install Python 3.12+ and `pip install -r requirements.txt`.
2. Put `OPENROUTER_API_KEY=...` in ignored `.env`. Optionally set `OPENROUTER_MODEL`; the default is `nvidia/nemotron-3.5-super-vl:free`.
3. Edit `sources.json` to add RSS or Atom feeds, copy `taste.example.md` to ignored `taste.md` if you want a profile, and edit tracked `prompt.md` to change the model's decision instructions.
4. Run `python src/run.py`. The result is `data/digests/YYYY-MM-DD.json`; another run that day returns the same validated digest.

To preview the current web interface locally, run `python -m http.server 8000 --bind 127.0.0.1 --directory web` and open `http://localhost:8000`. The preview uses the hosted Neon API and your local `.env` access token; changes to static files show after a browser refresh.

## Hosted single-user setup

The hosted path uses free tier services: Neon Postgres plus a Neon Function, a Render static site, and scheduled GitHub Actions. Verify each provider's current limits before relying on it. The site remembers its access token in browser storage on each device; the token is not included in the repository.

1. Create a Neon project in a region supporting Functions. Use a dedicated database. Apply `db/schema.sql` as the database owner, or set `DATABASE_URL` in ignored `.env` and run `python src/cloud_run.py setup`.
2. Set the same `DATABASE_URL` in `.env` and run `python src/cloud_run.py migrate` once to import local digest JSON, SQLite seen memory and feedback, and `taste.md`. The import is safe to retry.
3. Generate a random 16-character alphanumeric `SIFT_ACCESS_TOKEN` (for example `python -c 'import secrets,string; print("".join(secrets.choice(string.ascii_letters+string.digits) for _ in range(16)))'`). Keep it private. Deploy `api/index.js` as a Neon Function with `SIFT_ACCESS_TOKEN` and `SIFT_ORIGIN` set to the static site's exact `https://...` origin. Separate allowed origins with commas when a localhost preview also needs access, such as `https://sift-tanishq.onrender.com,http://localhost:8000`. Neon injects its own `DATABASE_URL` into the Function. The checked-in `neon.ts` declares the Function and secrets for `neon deploy --env .env`.
4. Set `window.SIFT_API_URL` in `web/config.js` to the Function invocation URL with a trailing slash. Deploy `web/` as a Render static site (no build command needed; publish directory `web`). Set its URL as `SIFT_ORIGIN` in Neon.
5. Add `DATABASE_URL` and `OPENROUTER_API_KEY` as GitHub repository Actions secrets. The daily workflow runs at 01:30 UTC; the weekly cleanup runs Sunday at 02:00 UTC. Both support manual `workflow_dispatch` runs. GitHub scheduled runs can be delayed, so the site shows the latest successful digest.

`python src/cloud_run.py run` also runs the hosted pipeline manually. It returns an existing digest for the current day and repairs seen memory. New runs write digest and seen memory together in Postgres. `python src/cloud_run.py cleanup` removes digests and seen memory older than 90 days; stars, taste, and feedback remain. The hosted Taste page edits the profile and decision prompt in Postgres; local runs read `taste.md` and `prompt.md`. Prompt changes affect only the next new digest.

Sift looks for `og:image`, `twitter:image`, and similar page metadata while checking article access. It keeps feed images when provided. Sites that do not expose a usable image may still produce text-only cards.

The web API is private to holders of the access token. Keep the token out of source, browser screenshots, and public chat. All installations are single-user; use separate credentials and databases for separate readers.
