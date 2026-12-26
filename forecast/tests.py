"""预测引擎测试：特征构造、模型训练与推理输出。"""

import tempfile
from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from datahub.models import AirQualityRecord, City, WeatherRecord
from forecast import engine
from forecast.models import ForecastModel


def seed_city(city: City, hours: int = 260) -> None:
    """构造连续的小时级监测数据，满足特征所需的滞后窗口。"""
    start = timezone.now().replace(minute=0, second=0, microsecond=0) - timedelta(hours=hours)
    air_rows, weather_rows = [], []
    for index in range(hours):
        stamp = start + timedelta(hours=index)
        pm2_5 = 30 + 12 * (index % 24) / 24 + (index % 7)
        air_rows.append(
            AirQualityRecord(
                city=city,
                timestamp=stamp,
                source="open-meteo",
                pm2_5=pm2_5,
                pm10=pm2_5 * 2,
                o3=60 + index % 10,
                no2=20,
                so2=6,
                co=0.5,
                aqi=int(min(300, pm2_5 * 1.6)),
                primary_pollutant="PM2.5",
                level="良",
            )
        )
        weather_rows.append(
            WeatherRecord(
                city=city,
                timestamp=stamp,
                source="open-meteo",
                temperature=20.0,
                humidity=60.0,
                pressure=1010.0,
                wind_speed=2.5,
                wind_direction=180.0,
                precipitation=0.0,
                weather_code=1,
                boundary_layer_height=900.0,
            )
        )
    AirQualityRecord.objects.bulk_create(air_rows)
    WeatherRecord.objects.bulk_create(weather_rows)


class ForecastEngineTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.city = City.objects.create(
            name="测试市", code="999999", province="测试省", latitude=30.0, longitude=120.0
        )
        seed_city(cls.city)

    def setUp(self):
        cache.clear()
        self.model_dir = tempfile.mkdtemp()
        self.settings_override = override_settings(MODEL_DIR=self.model_dir)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)

    def test_build_dataset_requires_data(self):
        empty_city = City.objects.create(
            name="空数据市", code="999998", province="测试省", latitude=31.0, longitude=121.0
        )
        with self.assertRaises(ValueError):
            engine.build_dataset(empty_city)

    def test_train_and_predict(self):
        record = engine.train(self.city, horizon=1)
        self.assertIsInstance(record, ForecastModel)
        self.assertEqual(record.horizon, 1)
        self.assertGreater(record.samples, 150)
        self.assertEqual(len(record.metrics), 1)
        self.assertIn("mae", record.metrics[0])

        result = engine.predict(self.city, horizon=1, auto_train=False)
        self.assertEqual(result["city"]["name"], "测试市")
        self.assertEqual(len(result["forecast"]["aqi"]), 1)
        self.assertGreaterEqual(result["forecast"]["aqi"][0], 0)
        self.assertLessEqual(result["forecast"]["aqi"][0], 500)
        self.assertEqual(result["model"]["id"], record.id)
        self.assertIn("peak_level", result["forecast"])

    def test_predict_without_model_raises(self):
        untrained = City.objects.create(
            name="未训练市", code="999997", province="测试省", latitude=29.0, longitude=119.0
        )
        seed_city(untrained, hours=200)
        with self.assertRaises(ValueError):
            engine.predict(untrained, horizon=1, auto_train=False)

    def test_windows_require_real_hours_but_not_future_weather(self):
        frame = engine.build_dataset(self.city)
        ts = frame.timestamp[120]
        frame.loc[121, "wind_speed"] = float("nan")
        self.assertIn(ts, engine.windows(frame, 3)[0].index)
        broken = frame.drop(index=121)
        self.assertNotIn(ts, engine.windows(broken, 3)[0].index)
        frame.loc[121, "source"] = "archive"
        self.assertNotIn(ts, engine.windows(frame, 3)[0].index)
