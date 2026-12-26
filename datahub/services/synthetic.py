"""离线模拟数据生成器。

当外网不可用（答辩现场断网、接口限流）时，保证系统仍可演示：
按城市基准污染水平、季节与日变化规律生成与真实数据分布近似的空气质量与气象序列。
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np

TZ = ZoneInfo("Asia/Shanghai")


def _hourly_index(days: int) -> list[datetime]:
    now = datetime.now(TZ).replace(minute=0, second=0, microsecond=0)
    start = now - timedelta(hours=days * 24 - 1)
    return [start + timedelta(hours=i) for i in range(days * 24)]


def generate_city_data(city, days: int = 60) -> tuple[list[dict], list[dict]]:
    """生成 (空气质量行, 气象行)，两者共用时间轴且污染物与气象存在相关性。"""
    days = max(1, days)
    rng = np.random.default_rng(abs(hash(city.code)) % (2**32))
    moments = _hourly_index(days)
    air_rows: list[dict] = []
    weather_rows: list[dict] = []

    # 气候带修正：纬度越高冬季越冷、污染越重
    cold_bias = (city.latitude - 30) * 0.9
    baseline = city.baseline_aqi

    wet_spell = 0.0
    for moment in moments:
        doy = moment.timetuple().tm_yday
        hour = moment.hour
        seasonal = math.cos(2 * math.pi * (doy - 12) / 365)  # 冬季 +1，夏季 -1
        diurnal = math.sin(2 * math.pi * (hour - 9) / 24)

        temperature = 16 + 11 * math.sin(2 * math.pi * (doy - 105) / 365) - cold_bias + 4.5 * diurnal
        temperature += rng.normal(0, 1.2)

        # 降水过程：连续若干小时
        if wet_spell > 0:
            wet_spell -= 1
            precipitation = max(0.0, rng.gamma(1.2, 1.1))
        elif rng.random() < 0.012:
            wet_spell = int(rng.integers(2, 8))
            precipitation = max(0.0, rng.gamma(1.6, 1.4))
        else:
            precipitation = 0.0

        humidity = np.clip(58 + 22 * seasonal * -1 + 12 * diurnal + rng.normal(0, 6) + precipitation * 3, 20, 99)
        wind_speed = float(np.clip(rng.gamma(2.2, 1.3) + 0.6, 0.3, 12))
        wind_direction = float((rng.normal(180, 70) + (doy * 2)) % 360)
        pressure = float(np.clip(1013 + 9 * seasonal + rng.normal(0, 3) - city.latitude * 0.15, 960, 1045))

        # 污染浓度：基准 × 季节 × 逆温(静风) × 降水清除 × 日变化 + 随机
        stagnation = 1.0 + max(0.0, 3.2 - wind_speed) * 0.28
        washout = 1.0 / (1.0 + 0.55 * precipitation)
        rush = 1.0 + 0.22 * math.exp(-((hour - 8) ** 2) / 4) + 0.26 * math.exp(-((hour - 20) ** 2) / 5)
        pm25 = baseline * (1 + 0.55 * seasonal) * stagnation * washout * rush
        pm25 *= float(np.clip(rng.lognormal(0, 0.18), 0.55, 1.9))
        pm25 = max(3.0, pm25)
        pm10 = pm25 * (1.55 + 0.25 * seasonal) + max(0.0, rng.normal(18, 7))
        no2 = max(4.0, pm25 * 0.52 + rng.normal(8, 4))
        so2 = max(1.0, pm25 * 0.11 + rng.normal(3, 2))
        co = max(0.15, pm25 / 85 + 0.25 + rng.normal(0, 0.08))
        ozone = max(12.0, 38 + 78 * max(0.0, -seasonal) * max(0.0, math.sin(math.pi * (hour - 7) / 12)) - pm25 * 0.22 + rng.normal(0, 9))
        blh = float(np.clip(760 - 420 * seasonal + wind_speed * 95 - pm25 * 0.7 + rng.normal(0, 90), 80, 2600))

        air_rows.append(
            {
                "timestamp": moment,
                "pm2_5": round(float(pm25), 1),
                "pm10": round(float(pm10), 1),
                "o3": round(float(ozone), 1),
                "no2": round(float(no2), 1),
                "so2": round(float(so2), 1),
                "co": round(float(co), 2),
            }
        )
        weather_rows.append(
            {
                "timestamp": moment,
                "temperature": round(float(temperature), 1),
                "humidity": round(float(humidity), 1),
                "pressure": round(float(pressure), 1),
                "wind_speed": round(wind_speed, 1),
                "wind_direction": round(wind_direction, 1),
                "precipitation": round(float(precipitation), 1),
                "weather_code": 61 if precipitation > 0.5 else (3 if humidity > 80 else 1),
                "boundary_layer_height": round(blh, 1),
            }
        )
    return air_rows, weather_rows
