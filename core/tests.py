"""页面与 REST API 冒烟测试。"""

from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from analytics.aqi import compute_aqi
from datahub.models import AirQualityRecord, City, WeatherRecord


class APISmokeTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.city = City.objects.create(
            name="测试市", code="999999", province="测试省", latitude=30.0, longitude=120.0
        )
        cls.other = City.objects.create(
            name="对照市", code="999998", province="测试省", latitude=31.0, longitude=121.0
        )
        start = timezone.now().replace(minute=0, second=0, microsecond=0) - timedelta(hours=96)
        for city, base in ((cls.city, 60.0), (cls.other, 90.0)):
            air_rows, weather_rows = [], []
            for index in range(96):
                stamp = start + timedelta(hours=index)
                pm2_5 = base + index % 12
                aqi = compute_aqi(
                    {"pm2_5": pm2_5, "pm10": pm2_5 * 2, "o3": 60, "no2": 20, "so2": 5, "co": 0.5}
                )
                air_rows.append(
                    AirQualityRecord(
                        city=city,
                        timestamp=stamp, source="open-meteo",
                        pm2_5=pm2_5,
                        pm10=pm2_5 * 2,
                        o3=60.0,
                        no2=20.0,
                        so2=5.0,
                        co=0.5,
                        aqi=aqi["aqi"],
                        primary_pollutant=aqi["primary_pollutant"],
                        level=aqi["level"],
                    )
                )
                weather_rows.append(
                    WeatherRecord(
                        city=city,
                        timestamp=stamp, source="open-meteo",
                        temperature=18.0 + index % 8,
                        humidity=50.0 + index % 20,
                        pressure=1008.0,
                        wind_speed=1.5 + index % 5 * 0.5,
                        wind_direction=180.0,
                        precipitation=0.0,
                        weather_code=1,
                        boundary_layer_height=850.0,
                    )
                )
            AirQualityRecord.objects.bulk_create(air_rows)
            WeatherRecord.objects.bulk_create(weather_rows)

    def setUp(self):
        cache.clear()

    def test_pages_render(self):
        for path in ["/", "/analysis/", "/forecast/", "/data/", "/assistant/"]:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)

    def test_cities_api(self):
        payload = self.client.get("/api/cities/").json()
        names = [item["name"] for item in payload["cities"]]
        self.assertIn("测试市", names)
        self.assertIn("对照市", names)

    def test_overview_api(self):
        response = self.client.get("/api/overview/", {"city": "测试市", "hours": 48})
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["city"]["name"], "测试市")
        self.assertEqual(len(payload["pollutants"]), 6)
        self.assertGreater(payload["current"]["aqi"], 0)
        ratios = [item["ratio"] for item in payload["pollutants"] if item["ratio"]]
        self.assertTrue(all(value >= 0 for value in ratios))

    def test_unknown_city_is_not_substituted(self):
        payload = self.client.get("/api/overview/", {"city": "不存在市"}).json()
        self.assertIn("detail", payload)

    def test_compare_api(self):
        payload = self.client.get("/api/compare/", {"cities": "测试市,对照市", "hours": 48}).json()
        self.assertEqual(len(payload["series"]), 2)

    def test_analysis_apis(self):
        for kind in ["correlation", "pattern", "scatter", "quality"]:
            with self.subTest(kind=kind):
                response = self.client.get(f"/api/analysis/{kind}/", {"city": "测试市", "days": 4})
                self.assertEqual(response.status_code, 200)
        correlation = self.client.get("/api/analysis/correlation/", {"city": "测试市", "days": 4}).json()
        self.assertIn("AQI", correlation["labels"])
        self.assertGreater(correlation["samples"], 0)

    def test_unknown_analysis_kind(self):
        response = self.client.get("/api/analysis/unknown/", {"city": "测试市"})
        self.assertEqual(response.status_code, 404)

    def test_records_api(self):
        payload = self.client.get(
            "/api/records/", {"city": "测试市", "page": 1, "page_size": 10}
        ).json()
        self.assertEqual(payload["total"], 96)
        self.assertEqual(len(payload["rows"]), 10)
        self.assertIn("temperature", payload["rows"][0])

    def test_records_level_filter(self):
        payload = self.client.get(
            "/api/records/", {"city": "测试市", "level": "良", "page_size": 5}
        ).json()
        self.assertTrue(all(row["level"] == "良" for row in payload["rows"]))

    def test_sync_logs_api(self):
        response = self.client.get("/api/sync/logs/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("logs", response.json())

    def test_assistant_api(self):
        response = self.client.post(
            "/api/assistant/", {"question": "测试市现在空气质量怎么样？", "city": "测试市"}, content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["answer"])
        self.assertEqual(payload["intent"], "status")

    def test_assistant_empty_question(self):
        response = self.client.post("/api/assistant/", {"question": " "}, content_type="application/json")
        self.assertEqual(response.status_code, 400)
