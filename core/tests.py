"""页面与 REST API 冒烟测试。"""

from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.core.cache import cache, caches
from django.core.management import get_commands, load_command_class
from django.template.loader import render_to_string
from django.test import TestCase, override_settings
from django.utils import timezone

from analytics.aqi import compute_aqi
from core.templatetags.assets import asset
from datahub.models import AirQualityRecord, City, WeatherRecord


@override_settings(LLM_API_KEY="")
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
                        timestamp=stamp,
                        source="open-meteo",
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
                        timestamp=stamp,
                        source="open-meteo",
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
        for page in ["dashboard", "map", "screen", "analysis", "forecast", "data", "assistant"]:
            with self.subTest(page=page):
                path = "/" if page == "dashboard" else f"/{page}/"
                response = self.client.get(path)
                script = "map" if page == "screen" else page
                for name in ["js/app.js", "js/charts.js", f"js/{script}.js", "css/app.css", "css/sense.css"]:
                    url = asset(name)
                    self.assertIn("?v=", url)
                    self.assertContains(response, f'"{url}"')
                self.assertContains(response, 'id="pageStatus"')

    def test_template_and_script_update_together(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            template = root / "sample.html"
            script = root / "sample.js"
            config = {**settings.TEMPLATES[0], "DIRS": [root]}
            with self.settings(TEMPLATES=[config], STATICFILES_DIRS=[root]):
                tag = "{% load assets %}{% asset 'sample.js' %}"
                template.write_text("old " + tag, encoding="utf-8")
                script.write_text("old", encoding="utf-8")
                old_url = asset("sample.js")
                self.assertEqual(render_to_string("sample.html"), "old " + old_url)
                template.write_text("new " + tag, encoding="utf-8")
                script.write_text("updated", encoding="utf-8")
                new_url = asset("sample.js")
                self.assertNotEqual(new_url, old_url)
                self.assertEqual(render_to_string("sample.html"), "new " + new_url)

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
        payload = self.client.get("/api/records/", {"city": "测试市", "page": 1, "page_size": 10}).json()
        self.assertEqual(payload["total"], 96)
        self.assertEqual(len(payload["rows"]), 10)
        self.assertIn("temperature", payload["rows"][0])

    def test_records_level_filter(self):
        payload = self.client.get("/api/records/", {"city": "测试市", "level": "良", "page_size": 5}).json()
        self.assertTrue(all(row["level"] == "良" for row in payload["rows"]))

    def test_sync_logs_api(self):
        response = self.client.get("/api/sync/logs/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("logs", response.json())

    def test_assistant_api(self):
        response = self.client.post(
            "/api/assistant/",
            {"question": "测试市现在空气质量怎么样？", "city": "测试市"},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["answer"])
        self.assertEqual(payload["intent"], "status")

    def test_assistant_empty_question(self):
        response = self.client.post("/api/assistant/", {"question": " "}, content_type="application/json")
        self.assertEqual(response.status_code, 400)

    def test_new_pages_and_time_windows(self):
        for url in ["/screen/", "/map/", "/account/", "/account/?register=1"]:
            self.assertEqual(self.client.get(url).status_code, 200)
        data = self.client.get("/api/analysis/quality/", {"city": "测试市", "days": 1}).json()
        self.assertEqual(data["air_records"], 24)
        self.assertEqual(data["completeness"], 100)
        self.assertEqual(self.client.get("/api/cities/").json()["ranking"][0]["count"], 24)

    def test_guests_cannot_mutate_data(self):
        for path in ["cities/remove", "places/adopt", "sync", "forecast", "preferences"]:
            res = self.client.post(f"/api/{path}/", {"city": "测试市"}, content_type="application/json")
            self.assertEqual(res.status_code, 403)
        self.assertTrue(City.objects.get(name="测试市").is_active)

    def test_default_server_and_independent_cookies(self):
        command = load_command_class(get_commands()["runserver"], "runserver")
        self.assertEqual(command.default_port, "8001")
        self.assertNotEqual(settings.SESSION_COOKIE_NAME, "sessionid")
        self.assertNotEqual(settings.CSRF_COOKIE_NAME, "csrftoken")
        self.assertIn(settings.CSRF_COOKIE_NAME, self.client.get("/account/").cookies)

    def test_register_logout_then_login(self):
        limits = caches["limits"]
        key = "auth:127.0.0.1"
        limits.delete(key)
        self.addCleanup(limits.delete, key)
        password = " Demo.Pass753! "
        registration = {
            "username": "demo-user",
            "password1": password,
            "password2": password,
            "action": "register",
        }
        response = self.client.post("/account/?register=1", registration)
        self.assertRedirects(response, "/account/")
        self.assertEqual(limits.get(key, 0), 0)
        self.client.post("/account/", {"action": "logout"})
        data = {"action": "login", "username": "demo-user", "password": password.strip()}
        response = self.client.post("/account/", data)
        self.assertTrue(response.context["form"].has_error("__all__", "invalid_login"))
        self.assertEqual(limits.get(key), 1)
        data["password"] = password
        response = self.client.post("/account/", data, follow=True)
        self.assertContains(response, "demo-user 的偏好")
        self.assertEqual(limits.get(key), 1)
        self.assertIn(settings.SESSION_COOKIE_NAME, self.client.cookies)

    def test_throttled_form_does_not_check_password(self):
        limits = caches["limits"]
        key = "auth:127.0.0.1"
        limits.set(key, 15, 300)
        self.addCleanup(limits.delete, key)
        with patch("django.contrib.auth.forms.authenticate") as authenticate:
            response = self.client.post(
                "/account/", {"action": "login", "username": "demo-user", "password": "dummy"}
            )
            self.assertContains(response, "5 分钟后重试")
            self.assertFalse(response.context["form"].is_bound)
            authenticate.assert_not_called()

    def test_profile_isolation_and_thresholds(self):
        from django.contrib.auth import get_user_model

        from core.models import Profile

        self.client.post(
            "/account/",
            {
                "action": "register",
                "username": "demo",
                "password1": "Course.Pass753!",
                "password2": "Course.Pass753!",
            },
        )
        self.client.post(
            "/account/",
            {
                "action": "save",
                "threshold": 1,
                "home": "测试市",
                "audience": "关注老人",
                "favorites": ["对照市"],
            },
        )
        self.client.post("/api/preferences/", {"city": "测试市"}, content_type="application/json")
        self.client.post(
            "/api/preferences/",
            {"chats": [{"messages": [{"text": "hi"}]}]},
            content_type="application/json",
        )
        p = Profile.objects.get()
        self.assertTrue(p.messages)
        self.assertEqual(p.audience, "关注老人")
        self.assertEqual(p.recent, ["测试市"])
        self.assertTrue(p.chats)
        self.client.force_login(get_user_model().objects.create_user("other"))
        self.assertEqual(self.client.get("/api/preferences/").json()["chats"], [])
        self.assertNotContains(self.client.get("/account/"), "达到你的提醒值")

    def test_natural_language_chart(self):
        data = self.client.post(
            "/api/assistant/",
            {"question": "对比测试市和对照市近2天的空气质量"},
            content_type="application/json",
        ).json()
        self.assertEqual(len(data["chart"]["series"]), 2)
        self.assertEqual(len(data["chart"]["times"]), 48)

    def test_cold_prediction_does_not_train(self):
        from forecast.models import ForecastModel

        data = self.client.get("/api/forecast/", {"city": "测试市"}).json()
        self.assertEqual(data["model"]["algorithm"], "持续性基线")
        self.assertFalse(ForecastModel.objects.exists())
