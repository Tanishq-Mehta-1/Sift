import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from decide import InvalidDecisionIndices, _decide_batch, decide_candidates
from models import ArticleCandidate, DigestItem


def candidate(index: int) -> ArticleCandidate:
    return ArticleCandidate(title=f"Story {index}", link=f"https://example.com/{index}")


def kept(article: ArticleCandidate) -> DigestItem:
    return DigestItem(
        title=article.title,
        link=article.link,
        status="keep",
        why_it_matters="Relevant technical story",
    )


class DecisionRetryTests(unittest.TestCase):
    def test_duplicate_model_indices_are_rejected(self):
        response = Mock()
        response.json.return_value = {
            "choices": [{"message": {"content": json.dumps({"decisions": [
                {"index": 0, "status": "keep", "why_it_matters": "Relevant", "skip_reason": None},
                {"index": 0, "status": "skip", "why_it_matters": None, "skip_reason": "Repeated"},
            ]})}}]
        }
        with patch("decide.requests.post", return_value=response):
            with self.assertRaisesRegex(InvalidDecisionIndices, r"returned indices \[0, 0\]"):
                _decide_batch([candidate(0), candidate(1)], "model", "key")

    def test_invalid_batch_is_retried_without_losing_articles(self):
        articles = [candidate(0), candidate(1)]
        with patch("decide._decide_batch", side_effect=[
            InvalidDecisionIndices("missing index"),
            [kept(article) for article in articles],
        ]) as decide:
            result = decide_candidates(articles, model_id="model", api_key="key")
        self.assertEqual([item.link for item in result], [article.link for article in articles])
        self.assertEqual(decide.call_count, 2)

    def test_persistently_invalid_batch_is_split(self):
        articles = [candidate(index) for index in range(4)]
        sizes = []

        def fake_decide(batch, *_):
            sizes.append(len(batch))
            if len(batch) > 2:
                raise InvalidDecisionIndices("missing index")
            return [kept(article) for article in batch]

        with patch("decide._decide_batch", side_effect=fake_decide):
            result = decide_candidates(articles, model_id="model", api_key="key")
        self.assertEqual(sizes, [4, 4, 2, 2])
        self.assertEqual([item.link for item in result], [article.link for article in articles])

    def test_invalid_single_article_still_fails(self):
        with patch("decide._decide_batch", side_effect=InvalidDecisionIndices("missing index")) as decide:
            with self.assertRaises(InvalidDecisionIndices):
                decide_candidates([candidate(0)], model_id="model", api_key="key")
        self.assertEqual(decide.call_count, 2)


if __name__ == "__main__":
    unittest.main()
