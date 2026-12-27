import json
from datetime import date
from unittest.mock import patch

import requests
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from assistant.engine import answer
from assistant.llm import events
from assistant.weather import POINTS, _locations
from datahub.models import City


@override_settings(LLM_API_KEY="fake", LLM_BASE_URL="https://test.invalid")
class StreamTests(SimpleTestCase):
    @patch("assistant.llm.requests.post")
    def test_no_secret_or_prompt_in_stream(self, post):
        response = post.return_value.__enter__.return_value
        response.iter_lines.return_value = [
            b'data: {"choices":[{"delta":{"content":"AQI"}}]}',
            b"data: [DONE]",
        ]
        rows = [
            json.loads(v) for v in events({"prompt": ["private"], "answer": "local"})
        ]
        self.assertEqual(rows, [{"delta": "AQI"}, {"answer": "AQI"}])

    @patch("assistant.llm.requests.post")
    def test_incomplete_stream_returns_local_answer(self, post):
        post.return_value.__enter__.return_value.iter_lines.return_value = [
            b"data: invalid"
        ]
        row = json.loads(list(events({"prompt": [], "answer": "local"}))[-1])
        self.assertEqual(row["answer"], "local")


@override_settings(LLM_API_KEY="")
@patch("assistant.weather.timezone.localdate", return_value=date(2026, 12, 31))
class DistrictWeatherTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        City.objects.create(
            name="宜宾",
            code="loc-yb",
            province="四川省",
            latitude=28.76,
            longitude=104.64,
        )
        City.objects.create(
            name="北京", code="110000", province="北京市", latitude=40, longitude=116
        )
        self.get = self.enterContext(patch("datahub.services.open_meteo.requests.get"))
        self.records = [
            {
                "location_id": i,
                "daily": {
                    "time": ["2027-01-01"],
                    "temperature_2m_min": [i],
                    "temperature_2m_max": [10 + i],
                    "weather_code": [3],
                    "precipitation_sum": [0],
                    "wind_speed_10m_max": [2],
                },
            }
            for i in range(10)
        ]
        del self.records[0]["location_id"]
        self.get.return_value.json.return_value = self.records

    def test_calendar_day_and_county_followup(self, _):
        q = "四川宜宾明天天气是什么"
        data = answer(q, "北京")
        params = self.get.call_args.kwargs["params"]
        self.assertEqual(params["start_date"], "2027-01-01")
        self.assertEqual(params["end_date"], params["start_date"])
        self.assertEqual(params["timezone"], "Asia/Shanghai")
        self.assertEqual(len(set(params["latitude"].split(","))), 10)
        self.assertEqual(len(data["weather"]["rows"]), 10)
        self.assertIn("翠屏区", data["answer"])
        self.assertNotIn("AQI", data["answer"])
        follow = answer("那翠屏区呢？", "北京", [{"role": "user", "text": q}])
        self.assertEqual([r["name"] for r in follow["weather"]["rows"]], ["翠屏区"])
        self.assertEqual(follow["weather"]["day"], "2027-01-01")
        self.get.assert_called_once()
        for record in self.records:
            record["daily"]["time"] = ["2027-01-02"]
        later = answer(
            "那后天呢？",
            "北京",
            [
                {"role": "user", "text": q},
                {"role": "user", "text": "那翠屏区呢？"},
            ],
        )
        self.assertEqual(later["weather"]["day"], "2027-01-02")
        self.assertEqual([r["name"] for r in later["weather"]["rows"]], ["翠屏区"])

    @override_settings(LLM_API_KEY="mock", LLM_MODEL="qwen-plus")
    @patch("assistant.llm.requests.post")
    def test_stream_keeps_detail_even_if_model_only_summarises(self, post, _):
        post.return_value.__enter__.return_value.iter_lines.return_value = [
            b'data: {"choices":[{"delta":{"content":"brief"}}]}',
            b"data: [DONE]",
        ]
        response = self.client.post(
            "/api/assistant/",
            {
                "city": "北京",
                "question": "宜宾明天天气怎么样",
                "stream": True,
            },
            content_type="application/json",
        )
        final = [json.loads(line) for line in response.streaming_content][-1]
        context = post.call_args.kwargs["json"]["messages"][-1]["content"]
        self.assertTrue(all(name in context for name in POINTS["宜宾"]))
        self.assertEqual(final["answer"], "brief")
        self.assertEqual(final["engine"], "qwen-plus")
        self.assertEqual(len(final["weather"]["rows"]), 10)
        self.assertNotIn("prompt", final)

    def test_mismatched_dates_and_missing_readings(self, _):
        self.records[0]["daily"]["time"] = ["2026-12-31"]
        self.records[1]["daily"]["temperature_2m_min"] = [None]
        self.records[2]["daily"]["precipitation_sum"] = [None]
        self.records[3], self.records[4] = self.records[4], self.records[3]
        data = answer("宜宾各区县明天天气", "宜宾")["weather"]
        self.assertEqual(data["missing"], ["翠屏区", "南溪区"])
        rows = {row["name"]: row for row in data["rows"]}
        self.assertIsNone(rows["叙州区"]["rain"])
        self.assertEqual(rows["江安县"]["low"], 3)

    def test_unknown_place_or_network_failure_does_not_invent_weather(self, _):
        self.assertNotIn("weather", answer("宜宾不存在区明天天气", "宜宾"))
        self.get.assert_not_called()
        self.get.side_effect = requests.Timeout()
        result = answer("明天宜宾天气", "宜宾")
        self.assertIn("暂不可用", result["answer"])
        self.assertNotIn("AQI", result["answer"])

    def test_district_matching(self, _):
        for name in ["长宁县", "兴文县", "叙州区", "屏山县"]:
            self.assertEqual(
                _locations("宜宾市" + name + "明天天气", "北京"), ("宜宾", [name])
            )
        self.assertEqual(_locations("南昌明天天气", "北京"), ("南昌", []))
        self.assertEqual(
            _locations("深圳市南山区明天天气", "北京"), ("深圳", ["南山区"])
        )
        with self.assertRaises(ValueError):
            _locations("朝阳区明天天气", "宜宾")
