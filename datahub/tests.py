from datetime import date
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from datahub.bootstrap import ensure_cities
from datahub.models import AirQualityRecord, City, WeatherRecord
from datahub.services.importer import import_all, import_city
from datahub.services.public_data import crawl, import_day, parse_daily


class PublicDataTests(TestCase):
    def setUp(self):
        self.city = City.objects.create(
            name="北京", code="110000", province="北京市", latitude=40, longitude=116
        )
        self.day = date(2026, 12, 24)
        self.csv = "date,hour,type,北京\n20261224,0,AQI,42\n20261224,0,PM2.5,28\n20261224,1,AQI,\n"

    @patch("datahub.services.public_data.download")
    def test_archive_wins_even_after_resync(self, download):
        download.return_value = self.csv
        self.assertEqual(import_day(self.day), 1)
        import_day(self.day)
        row = AirQualityRecord.objects.get()
        air = dict(timestamp=row.timestamp, pm2_5=115, pm10=140, co=1, so2=3, no2=10, o3=20)
        weather = dict(
            timestamp=row.timestamp,
            temperature=10,
            humidity=20,
            wind_speed=1,
            wind_direction=200,
            pressure=1010,
            precipitation=0,
            boundary_layer_height=550,
            weather_code=1,
        )
        import_city(self.city, fetched=([air], [weather], "Open-Meteo", ""))
        self.assertEqual(AirQualityRecord.objects.get().aqi, 42)
        self.assertEqual(WeatherRecord.objects.get().wind_speed, 1)

    def test_wrong_date_or_bad_csv_is_rejected(self):
        for text in ("<html>Error</html>", self.csv.replace("20261224", "20261225")):
            with self.assertRaises(ValueError):
                parse_daily(text, self.day, {"北京": self.city.pk})

    @patch("datahub.services.public_data.download")
    def test_html_and_subscript(self, download):
        download.side_effect = [
            '<a href="/xx/t20261225_123.shtml">全国环境空气质量状况</a>',
            "全国339个地级及以上城市PM<sub>2.5</sub>平均浓度为29.4，PM<sub>10</sub>平均浓度为50",
        ]
        self.assertEqual(crawl().pm25, 29.4)

    @patch("datahub.services.importer.open_meteo.fetch_air_quality", side_effect=TimeoutError("超时"))
    def test_failure_keeps_records(self, _):
        AirQualityRecord.objects.create(city=self.city, source="archive", timestamp=timezone.now(), aqi=58)
        results = import_all(city_names=["北京"])
        self.assertTrue(results[0]["skipped"])
        self.assertEqual(AirQualityRecord.objects.get().aqi, 58)
        self.assertFalse(WeatherRecord.objects.exists())

    @patch("datahub.services.open_meteo._request")
    def test_requested_weather_units(self, request):
        from datahub.services.open_meteo import fetch_weather

        request.return_value = {"hourly": {"time": ["2025-01-01T00:00"], "wind_speed_10m": [3]}}
        fetch_weather(self.city, 1)
        self.assertEqual(request.call_args.args[1]["wind_speed_unit"], "ms")

    def test_added_city_keeps_existing_local_id(self):
        original = City.objects.create(name="宜宾", code="loc-yb", latitude=28.76, longitude=104.64)
        ensure_cities()
        self.assertEqual(City.objects.get(name="宜宾").pk, original.pk)
        self.assertTrue(City.objects.filter(name="南充").exists())
