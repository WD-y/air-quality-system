import json
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from assistant.llm import events


@override_settings(LLM_API_KEY="fake", LLM_BASE_URL="https://test.invalid")
class StreamTests(SimpleTestCase):
    @patch("assistant.llm.requests.post")
    def test_no_secret_or_prompt_in_stream(self, post):
        response = post.return_value.__enter__.return_value
        response.iter_lines.return_value = [
            b'data: {"choices":[{"delta":{"content":"AQI"}}]}',
            b"data: [DONE]",
        ]
        rows = [json.loads(v) for v in events({"prompt": ["private"], "answer": "local"})]
        self.assertEqual(rows, [{"delta": "AQI"}, {"answer": "AQI"}])

    @patch("assistant.llm.requests.post")
    def test_incomplete_stream_returns_local_answer(self, post):
        post.return_value.__enter__.return_value.iter_lines.return_value = [b"data: invalid"]
        row = json.loads(list(events({"prompt": [], "answer": "local"}))[-1])
        self.assertEqual(row["answer"], "local")
