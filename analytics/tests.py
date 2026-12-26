"""分析层单元测试：AQI 计算、等级划分与数据清洗。"""

import pandas as pd
from django.test import SimpleTestCase

from analytics.aqi import aqi_level, compute_aqi, iaqi
from analytics.cleaning import clean_air_quality, clean_weather


class IAQITest(SimpleTestCase):
    """HJ 633—2026 线性内插与分档校验。"""

    def test_linear_interpolation(self):
        self.assertEqual(iaqi(35, "pm2_5"), 50)
        self.assertEqual(iaqi(55, "pm2_5"), 90)
        self.assertEqual(iaqi(5, "co"), 50)

    def test_out_of_range_clipped(self):
        self.assertEqual(iaqi(9999, "pm2_5"), 500)
        self.assertEqual(iaqi(-5, "pm2_5"), 0)

    def test_unknown_pollutant(self):
        self.assertIsNone(iaqi(10, "unknown"))
        self.assertIsNone(iaqi(None, "pm2_5"))

    def test_level_boundaries(self):
        self.assertEqual(aqi_level(50)["level"], "优")
        self.assertEqual(aqi_level(51)["level"], "良")
        self.assertEqual(aqi_level(150)["level"], "轻度污染")
        self.assertEqual(aqi_level(201)["level"], "重度污染")
        self.assertEqual(aqi_level(301)["level"], "严重污染")

    def test_compute_aqi_with_primary_pollutant(self):
        result = compute_aqi({"pm2_5": 55, "pm10": 50, "o3": 40, "no2": 20, "so2": 5, "co": 0.4})
        self.assertEqual(result["aqi"], 90)
        self.assertEqual(result["primary_pollutant"], "PM2.5")
        self.assertEqual(result["level"], "良")

    def test_compute_aqi_good_has_no_primary(self):
        result = compute_aqi({"pm2_5": 10, "pm10": 20, "o3": 30, "no2": 10, "so2": 2, "co": 0.2})
        self.assertEqual(result["level"], "优")
        self.assertEqual(result["primary_pollutant"], "")

    def test_compute_aqi_empty_input(self):
        result = compute_aqi({})
        self.assertEqual(result["aqi"], 0)


class CleaningTest(SimpleTestCase):
    """清洗流程：去重、补齐时次、越界置空、插补。"""

    @staticmethod
    def _air_rows(count: int = 6) -> list[dict]:
        base = pd.Timestamp("2026-01-01 00:00")
        return [
            {
                "timestamp": base + pd.Timedelta(hours=index),
                "pm2_5": 40 + index,
                "pm10": 80 + index,
                "o3": 50,
                "no2": 20,
                "so2": 5,
                "co": 0.5,
            }
            for index in range(count)
        ]

    def test_duplicate_removed(self):
        rows = self._air_rows() + [self._air_rows()[0]]
        frame, stats = clean_air_quality(rows)
        self.assertEqual(stats["duplicates"], 1)
        self.assertEqual(stats["raw"], 7)
        self.assertEqual(len(frame), 6)

    def test_missing_hour_filled(self):
        rows = self._air_rows()
        del rows[2]
        frame, stats = clean_air_quality(rows)
        self.assertEqual(stats["filled_hours"], 1)
        self.assertEqual(len(frame), 6)
        self.assertFalse(frame["pm2_5"].isna().any())

    def test_out_of_range_value_repaired(self):
        rows = self._air_rows()
        rows[2]["pm2_5"] = -50
        frame, _ = clean_air_quality(rows)
        self.assertTrue((frame["pm2_5"] >= 0).all())
        self.assertFalse(frame["pm2_5"].isna().any())
        self.assertGreater(float(frame["pm2_5"].iloc[2]), 0)

    def test_weather_wind_direction_encoded(self):
        base = pd.Timestamp("2026-01-01 00:00")
        rows = [
            {
                "timestamp": base + pd.Timedelta(hours=index),
                "temperature": 20.0,
                "humidity": 60.0,
                "pressure": 1010.0,
                "wind_speed": 2.0,
                "wind_direction": 90.0 * index,
                "precipitation": 0.0,
                "boundary_layer_height": 800.0,
                "weather_code": 1,
            }
            for index in range(4)
        ]
        frame, _ = clean_weather(rows)
        self.assertIn("wind_dir_sin", frame.columns)
        self.assertIn("wind_dir_cos", frame.columns)
        self.assertAlmostEqual(float(frame["wind_dir_sin"].iloc[1]), 1.0, places=6)
        self.assertAlmostEqual(float(frame["wind_dir_cos"].iloc[1]), 0.0, places=6)


class HourlyStandardTests(SimpleTestCase):
    def test_hourly_breakpoints_and_ties(self):
        for name, limit in {"pm10": 120, "pm2_5": 60, "o3": 200, "so2": 500, "no2": 200, "co": 10}.items():
            self.assertEqual(iaqi(limit, name), 100)
        self.assertEqual(iaqi(36, "pm2_5"), 52)
        self.assertEqual(iaqi(850, "so2"), 200)
        self.assertEqual(compute_aqi({"pm2_5": 60, "pm10": 120})["primary_pollutant"], "PM2.5、PM10")
