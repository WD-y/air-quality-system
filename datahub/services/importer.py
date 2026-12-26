"""数据采集 → 清洗 → 入库 的业务编排。"""

from __future__ import annotations

import logging
import time
from zoneinfo import ZoneInfo

from django.utils import timezone

from analytics.aqi import compute_aqi
from analytics.cleaning import clean_air_quality, clean_weather
from datahub.models import AirQualityRecord, City, SyncLog, WeatherRecord

from . import open_meteo, synthetic

logger = logging.getLogger(__name__)
TZ = ZoneInfo("Asia/Shanghai")


def _to_aware(value):
    moment = value.to_pydatetime() if hasattr(value, "to_pydatetime") else value
    if timezone.is_naive(moment):
        return moment.replace(tzinfo=TZ)
    return moment


def fetch_city_rows(
    city: City,
    days: int,
    allow_network: bool = True,
    allow_synthetic: bool = True,
) -> tuple[list[dict], list[dict], str, str]:
    """只做耗时的网络抓取与降级判断，供线程池并发调用；不写数据库。

    allow_synthetic=False 时网络失败不生成模拟数据，避免增量同步把已有真实数据覆盖成模拟值。
    """
    source = "Open-Meteo 公开接口"
    warning = ""
    air_rows: list[dict] = []
    weather_rows: list[dict] = []

    if allow_network:
        try:
            air_rows = open_meteo.fetch_air_quality(city, days)
            weather_rows = open_meteo.fetch_weather(city, days)
        except Exception as exc:  # 网络异常时按调用方策略决定是否降级
            warning = f"在线数据获取失败：{exc}"
            logger.warning("%s: %s", city.name, warning)
            air_rows, weather_rows = [], []

    if not air_rows or not weather_rows:
        if not allow_synthetic:
            return [], [], "跳过", warning or "在线数据获取失败，本次跳过"
        air_rows, weather_rows = synthetic.generate_city_data(city, days)
        source = "离线模拟数据"
        warning = f"在线数据获取失败，已切换离线模拟数据：{warning or '接口无数据'}"
    return air_rows, weather_rows, source, warning


def import_city(
    city: City,
    days: int = 60,
    allow_network: bool = True,
    fetched: tuple[list[dict], list[dict], str, str] | None = None,
) -> dict:
    """采集单个城市数据并入库，返回本次同步统计。

    fetched 传入已抓取的原始数据时跳过网络请求，便于并发抓取后串行入库。
    """
    started = time.perf_counter()
    air_rows, weather_rows, source, warning = fetched or fetch_city_rows(city, days, allow_network)

    air_frame, air_stats = clean_air_quality(air_rows)
    weather_frame, weather_stats = clean_weather(weather_rows)

    if air_frame.empty or weather_frame.empty:
        raise ValueError("清洗后数据为空，无法入库")

    air_objects = []
    aqi_values = []
    for row in air_frame.itertuples(index=False):
        values = {
            "pm2_5": _num(row.pm2_5),
            "pm10": _num(row.pm10),
            "o3": _num(row.o3),
            "no2": _num(row.no2),
            "so2": _num(row.so2),
            "co": _num(row.co),
        }
        result = compute_aqi(values)
        aqi_values.append(result["aqi"])
        air_objects.append(
            AirQualityRecord(
                city=city,
                timestamp=_to_aware(row.timestamp),
                aqi=result["aqi"],
                primary_pollutant=result["primary_pollutant"],
                level=result["level"],
                **values,
            )
        )

    weather_objects = []
    for row in weather_frame.itertuples(index=False):
        weather_objects.append(
            WeatherRecord(
                city=city,
                timestamp=_to_aware(row.timestamp),
                temperature=_num(row.temperature),
                humidity=_num(row.humidity),
                pressure=_num(row.pressure),
                wind_speed=_num(row.wind_speed),
                wind_direction=_num(row.wind_direction),
                precipitation=_num(row.precipitation),
                weather_code=int(row.weather_code) if not _is_nan(row.weather_code) else None,
                boundary_layer_height=_num(row.boundary_layer_height),
            )
        )

    AirQualityRecord.objects.bulk_create(
        air_objects,
        batch_size=800,
        update_conflicts=True,
        unique_fields=["city", "timestamp"],
        update_fields=["pm2_5", "pm10", "o3", "no2", "so2", "co", "aqi", "primary_pollutant", "level"],
    )
    WeatherRecord.objects.bulk_create(
        weather_objects,
        batch_size=800,
        update_conflicts=True,
        unique_fields=["city", "timestamp"],
        update_fields=[
            "temperature", "humidity", "pressure", "wind_speed", "wind_direction", "precipitation", "weather_code",
            "boundary_layer_height",
        ],
    )

    duration_ms = int((time.perf_counter() - started) * 1000)
    stats = {
        "air": air_stats,
        "weather": weather_stats,
        "source": source,
        "avg_aqi": round(sum(aqi_values) / len(aqi_values), 1) if aqi_values else 0,
        "warning": warning,
    }
    SyncLog.objects.create(
        city=city,
        source="open-meteo" if source.startswith("Open") else "synthetic",
        finished_at=timezone.now(),
        duration_ms=duration_ms,
        records=len(air_objects) + len(weather_objects),
        status="partial" if warning else "success",
        message=warning or f"成功写入 {len(air_objects)} 条空气记录、{len(weather_objects)} 条气象记录",
        stats=stats,
    )
    return {
        "city": city.name,
        "source": source,
        "records": len(air_objects) + len(weather_objects),
        "air_records": len(air_objects),
        "weather_records": len(weather_objects),
        "duration_ms": duration_ms,
        "avg_aqi": stats["avg_aqi"],
        "warning": warning,
        "stats": stats,
    }


def import_all(
    days: int = 60,
    city_names: list[str] | None = None,
    allow_network: bool = True,
    workers: int = 1,
    allow_synthetic: bool = True,
) -> list[dict]:
    """同步全部启用城市；workers>1 时多线程并发抓取、主线程串行入库，避免并发写 SQLite。"""
    from concurrent.futures import ThreadPoolExecutor

    from datahub.bootstrap import ensure_cities

    ensure_cities()
    cities = City.objects.filter(is_active=True)
    if city_names:
        cities = cities.filter(name__in=city_names)
    city_list = list(cities)
    results: list[dict] = []

    def store(city: City, fetched) -> None:
        if fetched[2] == "跳过":
            results.append({"city": city.name, "records": 0, "skipped": True, "warning": fetched[3]})
            return
        try:
            results.append(import_city(city, days=days, allow_network=allow_network, fetched=fetched))
        except Exception as exc:  # 单城市失败不影响其他城市
            logger.exception("城市 %s 同步失败", city.name)
            SyncLog.objects.create(
                city=city,
                source="open-meteo",
                finished_at=timezone.now(),
                status="failed",
                message=str(exc),
            )
            results.append({"city": city.name, "records": 0, "error": str(exc)})

    if workers <= 1 or len(city_list) <= 1:
        for city in city_list:
            store(city, fetch_city_rows(city, days, allow_network, allow_synthetic))
        return results

    batch_size = max(workers * 3, 4)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for start in range(0, len(city_list), batch_size):
            chunk = city_list[start : start + batch_size]
            fetched_list = list(
                pool.map(lambda item: fetch_city_rows(item, days, allow_network, allow_synthetic), chunk)
            )
            for city, fetched in zip(chunk, fetched_list):
                store(city, fetched)
    return results


def _num(value):
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if number != number else round(number, 2)


def _is_nan(value) -> bool:
    try:
        return float(value) != float(value)
    except (TypeError, ValueError):
        return True
