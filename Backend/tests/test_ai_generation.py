"""AI question generation: JSON retry, code-fence tolerance, near-duplicates."""
import json
import unittest
from types import SimpleNamespace

from fastapi import HTTPException

from app.services.question_service import QuestionService


def _reply(text):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])


class FakeClient:
    """Stands in for the OpenAI client; returns the given replies in order."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return _reply(reply)


KWARGS = {"model": "m", "messages": [{"role": "user", "content": "make questions"}]}
GOOD = json.dumps({"questions": [{"question_text": "What is 2+2?"}]})


class TestAIJsonCall(unittest.TestCase):
    def test_valid_reply_needs_one_call(self):
        client = FakeClient(GOOD)
        items = QuestionService._ai_json_call(client, KWARGS, "questions", "failed")
        self.assertEqual(items[0]["question_text"], "What is 2+2?")
        self.assertEqual(len(client.calls), 1)

    def test_code_fence_is_accepted(self):
        client = FakeClient("```json\n" + GOOD + "\n```")
        items = QuestionService._ai_json_call(client, KWARGS, "questions", "failed")
        self.assertEqual(len(items), 1)

    def test_bad_json_is_retried_once_with_feedback(self):
        client = FakeClient("Sure! Here are your questions:", GOOD)
        items = QuestionService._ai_json_call(client, KWARGS, "questions", "failed")
        self.assertEqual(len(items), 1)
        self.assertEqual(len(client.calls), 2)
        self.assertIn("not usable", client.calls[1]["messages"][-1]["content"])

    def test_validation_failure_is_retried(self):
        client = FakeClient(GOOD, GOOD)
        seen = []

        def validate(items):
            seen.append(1)
            return ["missing answer"] if len(seen) == 1 else []

        QuestionService._ai_json_call(client, KWARGS, "questions", "failed", validate=validate)
        self.assertEqual(len(client.calls), 2)

    def test_gives_up_after_two_bad_replies(self):
        client = FakeClient("nope", "still nope")
        with self.assertRaises(HTTPException) as ctx:
            QuestionService._ai_json_call(client, KWARGS, "questions", "failed")
        self.assertEqual(ctx.exception.status_code, 502)
        self.assertEqual(len(client.calls), 2)

    def test_provider_error_is_502(self):
        client = FakeClient(TimeoutError("slow"))
        with self.assertRaises(HTTPException) as ctx:
            QuestionService._ai_json_call(client, KWARGS, "questions", "AI generation failed")
        self.assertEqual(ctx.exception.detail, "AI generation failed")


class TestNearDuplicates(unittest.TestCase):
    def setUp(self):
        texts = {
            1: "What is the capital city of France?",
            2: "What is 2+2?",
            3: "Explain the process of photosynthesis in green plants.",
        }
        self.bank = [(qid, t, QuestionService._normalize_for_similarity(t)) for qid, t in texts.items()]

    def match(self, text):
        hit = QuestionService._find_similar(text, self.bank)
        return hit[0] if hit else None

    def test_exact_and_punctuation_changes(self):
        self.assertEqual(self.match("what is the capital city of france"), 1)
        self.assertEqual(self.match("What is the capital city of France ?!"), 1)

    def test_reordered_words(self):
        self.assertEqual(self.match("Explain the process of photosynthesis in green plants"), 3)
        self.assertEqual(self.match("In green plants, explain the process of photosynthesis."), 3)

    def test_different_numbers_are_not_duplicates(self):
        self.assertIsNone(self.match("What is 2+3?"))

    def test_unrelated_question(self):
        self.assertIsNone(self.match("Name the largest planet in the solar system."))


if __name__ == "__main__":
    unittest.main()
