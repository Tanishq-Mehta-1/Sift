# Sift

Sift turns Hacker News and configurable RSS/Atom feeds into a personal tech news digest. Its Python pipeline removes duplicates, skips clearly paywalled articles, and uses OpenRouter for structured keep/skip decisions.

The hosted reader is a Render static site. GitHub Actions generates a digest daily and cleans up old records weekly.

## Run locally

Install Python dependencies and set `OPENROUTER_API_KEY` in `.env`:

```sh
pip install -r requirements.txt
python src/run.py
```

This writes the dated JSON digest to `data/digests/`. To preview the web interface, start a local static server:

```sh
python -m http.server 8000 --bind 127.0.0.1 --directory web
```

Open `http://localhost:8000`. The preview uses the hosted Neon API; enter your Sift access token when prompted. Neon must allow `http://localhost:8000` in `SIFT_ORIGIN`. The local JSON digest is not automatically imported into Neon. Local collection reads feed URLs from `sources.json`; feeds added in the website are stored in Neon and used by the scheduled digest.

## Deploy the interface

In Render, choose **New → Static Site** and connect this repository on `main`. Set root directory to `web`, build command to `echo ready`, and publish directory to `.`; leave auto-deploy enabled. The static site redeploys changes to `web/` when they reach `main`. Publish changes to `api/index.js` through the Neon Function deployment so website source management is available. Add the site's exact URL to Neon `SIFT_ORIGIN` so the browser can call the API.
