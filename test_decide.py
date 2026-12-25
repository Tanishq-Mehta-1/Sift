import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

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
    def test_index_diagnostics_identify_missing_repeated_and_unexpected(self):
        response = Mock()
        response.json.return_value = {
            "choices": [{"finish_reason": "length", "message": {"content": json.dumps({"decisions": [
                {"index": 0, "status": "keep", "why_it_matters": "Relevant", "skip_reason": None},
                {"index": 0, "status": "skip", "why_it_matters": None, "skip_reason": "Repeated"},
                {"index": 5, "status": "skip", "why_it_matters": None, "skip_reason": "Wrong index"},
            ]})}}]
        }
        with patch("decide.requests.post", return_value=response):
            with self.assertRaisesRegex(
                InvalidDecisionIndices,
                r"expected_count=3 returned_count=3 missing=\[1, 2\] repeated=\[0\] unexpected=\[5\] finish_reason=length",
            ):
                _decide_batch([candidate(0), candidate(1), candidate(2)], "model", "key")

    def test_invalid_batch_is_retried_without_losing_articles(self):
        articles = [candidate(0), candidate(1)]
        with patch("decide._decide_batch", side_effect=[
            InvalidDecisionIndices("missing=[1]"),
            [kept(article) for article in articles],
        ]) as decide, self.assertLogs("decide", level="WARNING") as logs:
            result = decide_candidates(articles, model_id="model", api_key="secret-key")
        self.assertEqual([item.link for item in result], [article.link for article in articles])
        self.assertEqual(decide.call_count, 2)
        self.assertIn("input_range=0:2", logs.output[0])
        self.assertIn("attempt=1/2", logs.output[0])
        self.assertNotIn("secret-key", logs.output[0])

    def test_persistently_invalid_batch_is_split(self):
        articles = [candidate(index) for index in range(4)]
        sizes = []

        def fake_decide(batch, *_):
            sizes.append(len(batch))
            if len(batch) > 2:
                raise InvalidDecisionIndices("missing index")
            return [kept(article) for article in batch]

        with patch("decide._decide_batch", side_effect=fake_decide), \
                self.assertLogs("decide", level="WARNING") as logs:
            result = decide_candidates(articles, model_id="model", api_key="key")
        self.assertEqual(sizes, [4, 4, 2, 2])
        self.assertEqual([item.link for item in result], [article.link for article in articles])
        self.assertTrue(any("split_at=2" in line for line in logs.output))

    def test_invalid_single_article_still_fails(self):
        with patch("decide._decide_batch", side_effect=InvalidDecisionIndices("missing index")) as decide, \
                self.assertLogs("decide", level="WARNING"):
            with self.assertRaises(InvalidDecisionIndices):
                decide_candidates([candidate(0)], model_id="model", api_key="key")
        self.assertEqual(decide.call_count, 2)

    def test_http_failure_logs_status_without_response_or_key(self):
        error = requests.HTTPError("private response body", response=Mock(status_code=429))
        with patch("decide._decide_batch", side_effect=error), \
                self.assertLogs("decide", level="ERROR") as logs:
            with self.assertRaises(requests.HTTPError):
                decide_candidates([candidate(0)], model_id="model", api_key="secret-key")
        self.assertIn("input_range=0:1", logs.output[0])
        self.assertIn("error_type=HTTPError http_status=429", logs.output[0])
        self.assertNotIn("private response body", logs.output[0])
        self.assertNotIn("secret-key", logs.output[0])


if __name__ == "__main__":
    unittest.main()
