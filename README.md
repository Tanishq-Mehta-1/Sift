# Sift

Sift turns Hacker News and configurable RSS/Atom feeds into a personal tech news digest. Its Python pipeline removes duplicates, skips clearly paywalled articles, and uses OpenRouter for structured keep/skip decisions.

The reader is live at [sift-tanishq.onrender.com](https://sift-tanishq.onrender.com). GitHub Actions generates a digest daily and cleans up old records weekly.

## Run locally

1. Install dependencies: `pip install -r requirements.txt`.
2. Add `OPENROUTER_API_KEY` to `.env`.
3. Edit `sources.json`, `prompt.md`, or a local `taste.md` as needed.
4. Run `python src/run.py`. The dated digest is written to `data/digests/`.
