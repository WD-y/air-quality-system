"""统计分析服务：KPI、趋势、对比、相关性、分布特征。"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd
from django.core.cache import cache
from django.db.models import Avg, Count, Max
from django.utils import timezone

from analytics.aqi import LEVELS, POLLUTANT_LABELS, aqi_level
from datahub.models import AirQualityRecord, City, SyncLog, WeatherRecord

POLLUTANT_UNITS = {
    "pm2_5": "μg/m³",
    "pm10": "μg/m³",
    "o3": "μg/m³",
    "no2": "μg/m³",
    "so2": "μg/m³",
    "co": "mg/m³",
}
POLLUTANT_STANDARDS = {"pm2_5": 60, "pm10": 120, "o3": 200, "no2": 200, "so2": 500, "co": 10}


def get_city(name: str | None) -> City:
    if name:
        city = City.objects.filter(name=name, is_active=True).first()
        if city:
            return city
        raise ValueError(f"未找到启用的城市：{name}")
    city = City.objects.filter(is_active=True).first()
    if not city:
        raise City.DoesNotExist("系统中暂无城市数据，请先执行数据同步")
    return city


def _local(value):
    return timezone.localtime(value)


def _iso(value) -> str:
    if hasattr(value, "to_pydatetime"):
        value = value.to_pydatetime()
    if timezone.is_naive(value):
        return value.strftime("%Y-%m-%d %H:%M")
    return _local(value).strftime("%Y-%m-%d %H:%M")


def latest_data_time():
    """以库中最新监测时间为基准，避免数据断更后整站查询为空。"""
    return AirQualityRecord.objects.order_by("-timestamp").values_list("timestamp", flat=True).first()


def city_latest_time(city: City):
    """单个城市的最新监测时间：各城市同步进度可能不同。"""
    return (
        AirQualityRecord.objects.exclude(source="legacy")
        .filter(city=city)
        .order_by("-timestamp")
        .values_list("timestamp", flat=True)
        .first()
    )


def air_queryset(city: City, hours: int):
    anchor = city_latest_time(city)
    if anchor is None:
        return AirQualityRecord.objects.none()
    since = anchor - timedelta(hours=hours)
    return (
        AirQualityRecord.objects.exclude(source="legacy")
        .filter(city=city, timestamp__gt=since, timestamp__lte=anchor)
        .order_by("timestamp")
    )


def air_frame(city: City, hours: int) -> pd.DataFrame:
    rows = list(
        air_queryset(city, hours).values(
            "timestamp",
            "source",
            "pm2_5",
            "pm10",
            "o3",
            "no2",
            "so2",
            "co",
            "aqi",
            "primary_pollutant",
            "level",
        )
    )
    frame = pd.DataFrame(rows)
    if not frame.empty:
        frame["timestamp"] = (
            pd.to_datetime(frame["timestamp"]).dt.tz_convert("Asia/Shanghai").dt.tz_localize(None)
        )
    return frame


def weather_frame(city: City, hours: int) -> pd.DataFrame:
    anchor = city_latest_time(city) or timezone.now()
    since = anchor - timedelta(hours=hours)
    rows = list(
        WeatherRecord.objects.exclude(source="legacy")
        .filter(city=city, timestamp__gt=since, timestamp__lte=anchor)
        .order_by("timestamp")
        .values(
            "timestamp",
            "temperature",
            "humidity",
            "pressure",
            "wind_speed",
            "wind_direction",
            "precipitation",
            "weather_code",
            "boundary_layer_height",
        )
    )
    frame = pd.DataFrame(rows)
    if not frame.empty:
        frame["timestamp"] = (
            pd.to_datetime(frame["timestamp"]).dt.tz_convert("Asia/Shanghai").dt.tz_localize(None)
        )
    return frame


def cache_key(prefix: str, city: City, hours: int) -> str:
    latest = (
        AirQualityRecord.objects.exclude(source="legacy")
        .filter(city=city)
        .order_by("-timestamp")
        .values_list("timestamp", flat=True)
        .first()
    )
    stamp = int(latest.timestamp()) if latest else 0
    return f"aq:{prefix}:{city.code}:{hours}:{stamp}"


def overview(city: City, hours: int = 72, use_cache: bool = True) -> dict:
    key = cache_key("overview", city, hours)
    if use_cache:
        cached = cache.get(key)
        if cached:
            return cached

    frame = air_frame(city, max(hours, 168))
    weather = weather_frame(city, max(hours, 168))
    if frame.empty:
        raise ValueError(f"{city.name} 暂无监测数据，请先同步数据")

    current_row = frame.iloc[-1]
    trend_frame = frame.set_index("timestamp").asfreq("h").tail(hours).reset_index()
    level_info = aqi_level(current_row["aqi"])

    pollutants = []
    for field, label in POLLUTANT_LABELS.items():
        value = current_row.get(field)
        if pd.isna(value):
            value = None
        pollutants.append(
            {
                "key": field,
                "name": label,
                "value": round(float(value), 2) if value is not None else None,
                "unit": POLLUTANT_UNITS[field],
                "standard": POLLUTANT_STANDARDS[field],
                "ratio": round(float(value) / POLLUTANT_STANDARDS[field] * 100, 1) if value else 0,
            }
        )

    weather_now = {}
    if not weather.empty and weather.iloc[-1]["timestamp"] == current_row["timestamp"]:
        last_weather = weather.iloc[-1]
        weather_now = {
            "temperature": _round(last_weather["temperature"]),
            "humidity": _round(last_weather["humidity"]),
            "pressure": _round(last_weather["pressure"]),
            "wind_speed": _round(last_weather["wind_speed"]),
            "wind_direction": _round(last_weather["wind_direction"]),
            "precipitation": _round(last_weather["precipitation"]),
            "boundary_layer_height": _round(last_weather["boundary_layer_height"], 0),
            "weather_code": int(last_weather["weather_code"])
            if not pd.isna(last_weather["weather_code"])
            else 1,
        }

    yesterday = current_row["timestamp"] - timedelta(hours=24)
    prior = frame[frame["timestamp"] == yesterday]
    aqi_24h_ago = (
        int(prior.iloc[0]["aqi"])
        if not prior.empty and prior.iloc[0]["source"] == current_row["source"]
        else None
    )
    recent = frame[frame["timestamp"] > yesterday]
    last_week = frame.tail(24 * 7)

    ranking = city_ranking()

    distribution = {item[2]: 0 for item in LEVELS}
    for value in last_week["aqi"].tolist():
        distribution[aqi_level(value)["level"]] += 1

    daily = (
        frame.assign(date=frame["timestamp"].dt.strftime("%Y-%m-%d"))
        .groupby("date", as_index=False)["aqi"]
        .mean()
        .tail(7)
    )

    data_start = frame.iloc[0]["timestamp"]
    data_end = frame.iloc[-1]["timestamp"]

    result = {
        "city": city_payload(city),
        "updated_at": _iso(current_row["timestamp"]),
        "data_range": {
            "start": _iso(data_start),
            "end": _iso(data_end),
            "hours": int((data_end - data_start).total_seconds() // 3600) + 1,
        },
        "current": {
            "aqi": int(current_row["aqi"]),
            "level": level_info["level"],
            "color": level_info["color"],
            "advice": level_info["advice"],
            "primary_pollutant": current_row["primary_pollutant"] or "无",
            "time": _iso(current_row["timestamp"]),
            "source": current_row["source"],
            "aqi_24h_ago": aqi_24h_ago,
            "delta": int(current_row["aqi"] - aqi_24h_ago) if aqi_24h_ago is not None else None,
        },
        "pollutants": pollutants,
        "weather": weather_now,
        "trend": {
            "times": [_iso(value) for value in trend_frame["timestamp"]],
            "aqi": [int(value) if pd.notna(value) else None for value in trend_frame["aqi"]],
            "sources": [v if pd.notna(v) else None for v in trend_frame["source"]],
            "pm2_5": [_round(value) for value in trend_frame["pm2_5"]],
            "pm10": [_round(value) for value in trend_frame["pm10"]],
            "o3": [_round(value) for value in trend_frame["o3"]],
        },
        "summary": {
            "avg_aqi": round(float(recent["aqi"].mean()), 1),
            "max_aqi": int(recent["aqi"].max()),
            "min_aqi": int(recent["aqi"].min()),
            "good_hours": int((last_week["aqi"] <= 100).sum()),
            "avg_pm2_5": _round(recent["pm2_5"].mean()),
            "avg_pm10": _round(recent["pm10"].mean()),
            "records_7d": int(len(last_week)),
        },
        "ranking": ranking,
        "distribution": distribution,
        "daily": {"dates": daily["date"].tolist(), "aqi": [round(v, 1) for v in daily["aqi"].tolist()]},
    }
    if use_cache:
        cache.set(key, result, 120)
    return result


def city_ranking(hours: int = 24, offset: int = 0) -> list[dict]:
    """同一截止时刻，比较两个不重叠的等长窗口。"""
    from django.db.models import Q

    qs = AirQualityRecord.objects.filter(city__is_active=True).exclude(source="legacy")
    end = qs.order_by("-timestamp").values_list("timestamp", flat=True).first()
    if not end:
        return []
    end -= timedelta(days=offset)
    key = f"ranking:{hours}:{end.timestamp()}"
    cached = cache.get(key)
    if cached is not None:
        return cached
    start = end - timedelta(hours=hours)
    current = Q(timestamp__gt=start)
    rows = (
        qs.filter(timestamp__gt=start - timedelta(hours=hours), timestamp__lte=end)
        .order_by()
        .values("city_id", "city__name", "city__province", "city__latitude", "city__longitude")
        .annotate(
            avg=Avg("aqi", filter=current),
            n=Count("id", filter=current),
            prev=Avg("aqi", filter=~current),
            pn=Count("id", filter=~current),
            pm25=Avg("pm2_5", filter=current),
            pm10=Avg("pm10", filter=current),
            o3=Avg("o3", filter=current),
            last=Max("timestamp"),
        )
    )
    result = []
    for row in rows:
        if row["n"] < hours * 0.75:
            continue
        level = aqi_level(row["avg"])
        result.append(
            {
                "city": row["city__name"],
                "city_id": row["city_id"],
                "province": row["city__province"],
                "coords": [row["city__longitude"], row["city__latitude"]],
                "end": _iso(end),
                "aqi": _round(row["avg"]),
                "level": level["level"],
                "color": level["color"],
                "count": row["n"],
                "pm25": _round(row["pm25"]),
                "pm10": _round(row["pm10"]),
                "o3": _round(row["o3"]),
                "change": _round(row["prev"] - row["avg"]) if row["pn"] >= hours * 0.75 else None,
            }
        )
    result.sort(key=lambda item: item["aqi"])
    cache.set(key, result, 90)
    return result


def city_payload(city: City) -> dict:
    return {
        "id": city.id,
        "name": city.name,
        "code": city.code,
        "province": city.province,
        "latitude": city.latitude,
        "longitude": city.longitude,
    }


def compare(cities: list[str], hours: int = 72) -> dict:
    series = []
    for name in cities:
        city = get_city(name)
        frame = air_frame(city, hours)
        if frame.empty:
            continue
        series.append(
            {
                "city": city.name,
                "times": [_iso(value) for value in frame["timestamp"]],
                "aqi": [int(value) for value in frame["aqi"]],
                "pm2_5": [_round(value) for value in frame["pm2_5"]],
                "pm10": [_round(value) for value in frame["pm10"]],
                "o3": [_round(value) for value in frame["o3"]],
                "avg_aqi": round(float(frame["aqi"].mean()), 1),
            }
        )
    return {"series": series}


def correlation(city: City, days: int = 30) -> dict:
    frame = air_frame(city, days * 24)
    weather = weather_frame(city, days * 24)
    if frame.empty or weather.empty:
        raise ValueError("缺少有效的空气或气象记录")
    merged = pd.merge(frame, weather, on="timestamp", how="inner")
    if merged.empty:
        raise ValueError("无对齐样本")
    columns = {
        "aqi": "AQI",
        "pm2_5": "PM2.5",
        "pm10": "PM10",
        "o3": "O₃",
        "no2": "NO₂",
        "so2": "SO₂",
        "co": "CO",
        "temperature": "气温",
        "humidity": "湿度",
        "pressure": "气压",
        "wind_speed": "风速",
        "precipitation": "降水",
    }
    data = merged[list(columns)].apply(pd.to_numeric, errors="coerce")
    matrix = data.corr().round(3)
    return {
        "labels": [columns[c] for c in list(columns)],
        "values": [[None if pd.isna(v) else float(v) for v in row] for row in matrix.values.tolist()],
        "samples": int(len(merged)),
        "insights": _correlation_insights(matrix, data),
        "data_range": {
            "start": _iso(merged.iloc[0]["timestamp"]),
            "end": _iso(merged.iloc[-1]["timestamp"]),
            "samples": int(len(merged)),
        },
    }


def _correlation_insights(matrix: pd.DataFrame, data: pd.DataFrame) -> list[str]:
    if "aqi" not in matrix.columns:
        return []
    insights = []
    for column, label in [
        ("wind_speed", "风速"),
        ("humidity", "湿度"),
        ("temperature", "气温"),
        ("precipitation", "降水"),
    ]:
        value = matrix.loc["aqi", column]
        if pd.isna(value):
            continue
        direction = "负相关" if value < 0 else "正相关"
        strength = "强" if abs(value) >= 0.6 else ("中等" if abs(value) >= 0.3 else "弱")
        insights.append(f"AQI 与{label}呈{strength}{direction}（r={value:.2f}）")
    return insights


def pattern(city: City, days: int = 14) -> dict:
    frame = air_frame(city, days * 24)
    if frame.empty:
        raise ValueError(f"{city.name} 数据不足，无法进行时段分析")
    frame["hour"] = frame["timestamp"].dt.hour
    frame["weekday"] = frame["timestamp"].dt.dayofweek
    frame["date"] = frame["timestamp"].dt.date
    by_hour = frame.groupby("hour")["aqi"].mean().reindex(range(24))
    by_weekday = frame.groupby("weekday")["aqi"].mean().reindex(range(7))
    daily = frame.groupby("date")["aqi"].agg(["mean", "max", "min"]).reset_index()
    return {
        "hourly": {
            "hours": [f"{h:02d}:00" for h in range(24)],
            "aqi": [_round(v) for v in by_hour.tolist()],
        },
        "weekly": {
            "labels": ["周一", "周二", "周三", "周四", "周五", "周六", "周日"],
            "aqi": [_round(v) for v in by_weekday.tolist()],
        },
        "months": [
            {"month": str(period), "mean": _round(group.aqi.mean()), "count": len(group)}
            for period, group in frame.groupby(frame.timestamp.dt.to_period("M"))
        ],
        "calendar": [
            {
                "date": str(row["date"]),
                "avg": round(float(row["mean"]), 1),
                "max": round(float(row["max"]), 1),
                "min": round(float(row["min"]), 1),
            }
            for row in daily.to_dict("records")
        ],
        "data_range": {
            "start": _iso(frame.iloc[0]["timestamp"]),
            "end": _iso(frame.iloc[-1]["timestamp"]),
        },
    }


def scatter(city: City, days: int = 30) -> dict:
    frame = air_frame(city, days * 24)
    weather = weather_frame(city, days * 24)
    if frame.empty or weather.empty:
        raise ValueError("缺少有效的空气或气象记录")
    merged = pd.merge(frame, weather, on="timestamp", how="inner")
    if merged.empty:
        raise ValueError("无对齐样本")
    if merged.empty:
        raise ValueError(f"{city.name} 数据不足")
    points = [
        {
            "x": _round(row["wind_speed"]),
            "y": _round(row["pm2_5"]),
            "aqi": int(row["aqi"]),
        }
        for row in merged.to_dict("records")
        if not pd.isna(row["wind_speed"]) and not pd.isna(row["pm2_5"])
    ]
    return {
        "points": points,
        "samples": len(points),
        "data_range": {
            "start": _iso(merged.iloc[0]["timestamp"]),
            "end": _iso(merged.iloc[-1]["timestamp"]),
            "samples": len(points),
        },
    }


def data_quality(city: City, days: int = 30) -> dict:
    anchor = city_latest_time(city) or timezone.now()
    since = anchor - timedelta(hours=days * 24)
    days = max(days, 1)
    air = air_queryset(city, days * 24)
    air_count = air.count()
    weather = WeatherRecord.objects.exclude(source="legacy").filter(
        city=city, timestamp__gt=since, timestamp__lte=anchor
    )
    weather_count = weather.count()
    latest_log = SyncLog.objects.filter(city=city).first()
    avg_aqi = (
        AirQualityRecord.objects.exclude(source="legacy")
        .filter(city=city, timestamp__gt=since, timestamp__lte=anchor)
        .aggregate(value=Avg("aqi"))["value"]
    )
    return {
        "air_records": air_count,
        "weather_records": weather_count,
        "expected": days * 24,
        "completeness": round(
            weather.filter(timestamp__in=air.values("timestamp")).count() / (days * 24) * 100, 1
        )
        if days
        else 0,
        "avg_aqi": round(float(avg_aqi), 1) if avg_aqi else 0,
        "latest_sync": {
            "time": _iso(latest_log.started_at) if latest_log else "",
            "status": latest_log.get_status_display() if latest_log else "未同步",
            "source": latest_log.source if latest_log else "-",
            "records": latest_log.records if latest_log else 0,
            "stats": latest_log.stats if latest_log else {},
        },
    }


def _round(value, digits: int = 1):
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if np.isnan(number):
        return None
    return round(number, digits)
