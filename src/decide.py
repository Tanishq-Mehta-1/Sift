import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

import requests
from pydantic import BaseModel, ConfigDict, model_validator

from models import ArticleCandidate, DigestItem
from taste import TasteContext

API_URL = "https://openrouter.ai/api/v1/chat/completions"
MAX_SUMMARY_CHARS = 1500
MAX_BATCH_WORKERS = 2
INVALID_BATCH_ATTEMPTS = 2
PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompt.md"
MAX_PROMPT_CHARS = 8000


def read_prompt(path: Path = PROMPT_PATH) -> str:
    prompt = path.read_text(encoding="utf-8").strip()
    if not prompt or len(prompt) > MAX_PROMPT_CHARS:
        raise ValueError(f"Prompt must contain 1–{MAX_PROMPT_CHARS} characters")
    return prompt


SYSTEM_PROMPT = read_prompt()


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int
    status: Literal["keep", "skip"]
    why_it_matters: str | None
    skip_reason: str | None

    @model_validator(mode="after")
    def check_reason(self) -> "Decision":
        if self.status == "keep":
            if not (self.why_it_matters or "").strip() or self.skip_reason is not None:
                raise ValueError("keep requires why_it_matters and a null skip_reason")
        elif not (self.skip_reason or "").strip() or self.why_it_matters is not None:
            raise ValueError("skip requires skip_reason and a null why_it_matters")
        return self


class BatchDecisions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decisions: list[Decision]


class InvalidDecisionIndices(ValueError):
    """The model omitted, repeated, or invented an article index."""


def _decide_batch(
    batch: list[ArticleCandidate],
    model_id: str,
    api_key: str,
    taste_context: TasteContext | None = None,
    system_prompt: str = SYSTEM_PROMPT,
) -> list[DigestItem]:
    articles = [
        {
            "index": index,
            "title": candidate.title,
            "link": candidate.link,
            "summary": (candidate.summary or "")[:MAX_SUMMARY_CHARS],
        }
        for index, candidate in enumerate(batch)
    ]
    messages = [{"role": "system", "content": system_prompt}]
    if taste_context and (taste_context.profile or taste_context.feedback):
        messages.append(
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "reader_profile": taste_context.profile,
                        "interest_feedback": [
                            example.model_dump(mode="json")
                            for example in taste_context.feedback
                        ],
                    },
                    ensure_ascii=False,
                ),
            }
        )
    messages.append({"role": "user", "content": json.dumps(articles, ensure_ascii=False)})

    payload = {
        "model": model_id,
        "messages": messages,
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "sift_decisions",
                "strict": True,
                "schema": BatchDecisions.model_json_schema(),
            },
        },
        "provider": {"require_parameters": True},
    }
    response = requests.post(
        API_URL,
        json=payload,
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=60,
    )
    response.raise_for_status()
    try:
        content = response.json()["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("OpenRouter returned no decision message") from exc
    if not isinstance(content, str):
        raise ValueError("OpenRouter decision message is not text")

    result = BatchDecisions.model_validate_json(content)
    indices = [decision.index for decision in result.decisions]
    if sorted(indices) != list(range(len(batch))):
        raise InvalidDecisionIndices(
            f"Model returned indices {indices}; expected each index from 0 to {len(batch) - 1} exactly once"
        )

    items: list[DigestItem] = []
    for decision in sorted(result.decisions, key=lambda item: item.index):
        candidate = batch[decision.index]
        items.append(
            DigestItem(
                title=candidate.title,
                link=candidate.link,
                summary=(candidate.summary or "")[:MAX_SUMMARY_CHARS] or None,
                image_url=candidate.image_url,
                status=decision.status,
                why_it_matters=decision.why_it_matters,
                skip_reason=decision.skip_reason,
            )
        )
    return items


def decide_candidates(
    candidates: list[ArticleCandidate],
    *,
    batch_size: int = 8,
    model_id: str | None = None,
    api_key: str | None = None,
    taste_context: TasteContext | None = None,
    system_prompt: str | None = None,
) -> list[DigestItem]:
    """Classify candidates, retrying invalid model indices in smaller batches."""
    if not 1 <= batch_size <= 8:
        raise ValueError("batch_size must be between 1 and 8")
    if not candidates:
        return []
    system_prompt = read_prompt() if system_prompt is None else system_prompt.strip()
    if not system_prompt or len(system_prompt) > MAX_PROMPT_CHARS:
        raise ValueError(f"Prompt must contain 1–{MAX_PROMPT_CHARS} characters")
    model_id = model_id or os.getenv("OPENROUTER_MODEL")
    api_key = api_key or os.getenv("OPENROUTER_API_KEY")
    if not model_id or not api_key:
        raise ValueError("Set OPENROUTER_MODEL and OPENROUTER_API_KEY")

    batches = [
        candidates[start : start + batch_size]
        for start in range(0, len(candidates), batch_size)
    ]

    def classify(batch: list[ArticleCandidate]) -> list[DigestItem]:
        for attempt in range(INVALID_BATCH_ATTEMPTS):
            try:
                return _decide_batch(batch, model_id, api_key, taste_context, system_prompt)
            except InvalidDecisionIndices as exc:
                print(
                    f"Invalid decision indices for a batch of {len(batch)} "
                    f"(attempt {attempt + 1}/{INVALID_BATCH_ATTEMPTS}): {exc}",
                    flush=True,
                )
                if attempt + 1 == INVALID_BATCH_ATTEMPTS:
                    if len(batch) == 1:
                        raise
                    midpoint = len(batch) // 2
                    return classify(batch[:midpoint]) + classify(batch[midpoint:])
        raise AssertionError("Unreachable decision retry state")

    with ThreadPoolExecutor(max_workers=MAX_BATCH_WORKERS) as executor:
        results = executor.map(classify, batches)
        return [item for batch_items in results for item in batch_items]
