"""Open-Meteo 公开接口采集器：空气质量 + 气象数据（无需 API Key）。"""

from __future__ import annotations

import logging
from datetime import date, datetime
from math import isfinite
from zoneinfo import ZoneInfo

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

TZ = ZoneInfo("Asia/Shanghai")

AIR_VARIABLES = [
    "pm2_5",
    "pm10",
    "ozone",
    "nitrogen_dioxide",
    "sulphur_dioxide",
    "carbon_monoxide",
]
AIR_FIELD_MAP = {
    "pm2_5": "pm2_5",
    "pm10": "pm10",
    "ozone": "o3",
    "nitrogen_dioxide": "no2",
    "sulphur_dioxide": "so2",
    "carbon_monoxide": "co",
}

WEATHER_VARIABLES = [
    "temperature_2m",
    "relative_humidity_2m",
    "pressure_msl",
    "wind_speed_10m",
    "wind_direction_10m",
    "precipitation",
    "weather_code",
    "boundary_layer_height",
]
WEATHER_FIELD_MAP = {
    "temperature_2m": "temperature",
    "relative_humidity_2m": "humidity",
    "pressure_msl": "pressure",
    "wind_speed_10m": "wind_speed",
    "wind_direction_10m": "wind_direction",
    "precipitation": "precipitation",
    "weather_code": "weather_code",
    "boundary_layer_height": "boundary_layer_height",
}


class DataSourceError(RuntimeError):
    """数据源不可用"""


def _request(url: str, params: dict, timeout: float | None = None) -> dict:
    timeout = timeout or settings.DATA_SOURCE["timeout"]
    response = requests.get(url, params=params, timeout=timeout)
    if response.status_code != 200:
        raise DataSourceError(f"接口返回 {response.status_code}: {response.text[:120]}")
    payload = response.json()
    if "hourly" not in payload:
        raise DataSourceError(f"接口数据格式异常: {str(payload)[:120]}")
    return payload


def _parse(value, cast=float):
    if value is None:
        return None
    try:
        return cast(value)
    except (TypeError, ValueError):
        return None


def fetch_air_quality(city, days: int) -> list[dict]:
    """抓取指定城市近 N 小时的逐小时空气质量数据。"""
    days = max(1, min(days, settings.DATA_SOURCE["max_past_days"]))
    payload = _request(
        settings.DATA_SOURCE["air_quality_url"],
        {
            "latitude": city.latitude,
            "longitude": city.longitude,
            "hourly": ",".join(AIR_VARIABLES),
            "past_days": days,
            "forecast_days": 1,
            "timezone": "Asia/Shanghai",
        },
    )
    times = payload["hourly"].get("time", [])
    now = datetime.now(TZ)
    rows = []
    for index, raw_time in enumerate(times):
        moment = datetime.fromisoformat(raw_time).replace(tzinfo=TZ)
        if moment > now:
            continue
        row = {"timestamp": moment}
        for source_field, target_field in AIR_FIELD_MAP.items():
            series = payload["hourly"].get(source_field) or []
            value = _parse(series[index] if index < len(series) else None)
            # 接口 CO 单位为 μg/m³，系统内统一使用 mg/m³
            if value is not None and target_field == "co":
                value = round(value / 1000, 3)
            row[target_field] = value
        if any(row[key] is not None for key in AIR_FIELD_MAP.values()):
            rows.append(row)
    if not rows:
        raise DataSourceError("空气质量接口未返回有效数据")
    logger.info("抓取 %s 空气质量 %s 条", city.name, len(rows))
    return rows


def fetch_weather(city, days: int) -> list[dict]:
    """抓取指定城市近 N 小时的逐小时气象数据。"""
    days = max(1, min(days, settings.DATA_SOURCE["max_past_days"]))
    payload = _request(
        settings.DATA_SOURCE["weather_url"],
        {
            "latitude": city.latitude,
            "longitude": city.longitude,
            "hourly": ",".join(WEATHER_VARIABLES),
            "wind_speed_unit": "ms",
            "past_days": days,
            "forecast_days": 1,
            "timezone": "Asia/Shanghai",
        },
    )
    times = payload["hourly"].get("time", [])
    now = datetime.now(TZ)
    rows = []
    for index, raw_time in enumerate(times):
        moment = datetime.fromisoformat(raw_time).replace(tzinfo=TZ)
        if moment > now:
            continue
        row = {"timestamp": moment}
        for source_field, target_field in WEATHER_FIELD_MAP.items():
            series = payload["hourly"].get(source_field) or []
            value = series[index] if index < len(series) else None
            row[target_field] = _parse(
                value, int if target_field == "weather_code" else float
            )
        if any(row[key] is not None for key in WEATHER_FIELD_MAP.values()):
            rows.append(row)
    if not rows:
        raise DataSourceError("气象接口未返回有效数据")
    logger.info("抓取 %s 气象 %s 条", city.name, len(rows))
    return rows


def fetch_forecast_weather(
    city, hours: int = 48, timeout: float | None = None
) -> list[dict]:
    """获取未来逐小时气象预报，用于预测模块的特征输入与问答天气播报。"""
    payload = _request(
        settings.DATA_SOURCE["weather_url"],
        {
            "latitude": city.latitude,
            "longitude": city.longitude,
            "hourly": ",".join(WEATHER_VARIABLES),
            "wind_speed_unit": "ms",
            "forecast_days": 3,
            "timezone": "Asia/Shanghai",
        },
        timeout=timeout,
    )
    times = payload["hourly"].get("time", [])
    now = datetime.now(TZ).replace(minute=0, second=0, microsecond=0)
    rows = []
    for index, raw_time in enumerate(times):
        moment = datetime.fromisoformat(raw_time).replace(tzinfo=TZ)
        if moment < now:
            continue
        row = {"timestamp": moment}
        for source_field, target_field in WEATHER_FIELD_MAP.items():
            series = payload["hourly"].get(source_field) or []
            value = series[index] if index < len(series) else None
            row[target_field] = _parse(
                value, int if target_field == "weather_code" else float
            )
        rows.append(row)
        if len(rows) >= hours:
            break
    return rows


def fetch_daily_weather(points: dict, day: date, timeout=8) -> dict:
    """按北京时间取单日多坐标预报。缺失点不借用相邻地点的数据。"""
    if not points:
        return {}
    names = list(points)
    response = requests.get(
        settings.DATA_SOURCE["weather_url"],
        params={
            "latitude": ",".join(str(lat) for lat, _ in points.values()),
            "longitude": ",".join(str(lon) for _, lon in points.values()),
            "start_date": day.isoformat(),
            "end_date": day.isoformat(),
            "timezone": "Asia/Shanghai",
            "daily": "weather_code,temperature_2m_min,temperature_2m_max,precipitation_sum,wind_speed_10m_max",
            "wind_speed_unit": "ms",
        },
        timeout=timeout,
    )
    response.raise_for_status()
    payload = response.json()
    records = payload if isinstance(payload, list) else [payload]
    result = {}

    def value(daily, field):
        series = daily.get(field)
        number = _parse(series[0]) if isinstance(series, list) and series else None
        return number if number is not None and isfinite(number) else None

    for index, record in enumerate(records):
        if not isinstance(record, dict):
            continue
        # Open-Meteo 的首个位置通常省略 location_id，后续位置按编号配对。
        pos = record.get("location_id", index if len(records) == len(names) else None)
        daily = record.get("daily") or {}
        if not isinstance(pos, int) or not 0 <= pos < len(names):
            continue
        if not isinstance(daily, dict) or daily.get("time") != [day.isoformat()]:
            continue

        low, high = (
            value(daily, "temperature_2m_min"),
            value(daily, "temperature_2m_max"),
        )
        if low is None or high is None or low > high:
            continue
        result[names[pos]] = {
            "low": low,
            "high": high,
            "code": value(daily, "weather_code"),
            "rain": value(daily, "precipitation_sum"),
            "wind": value(daily, "wind_speed_10m_max"),
        }
    return result
