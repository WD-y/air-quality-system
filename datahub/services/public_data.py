"""公开公告与逐小时监测归档。保留发布 AQI，不用模型重算归档值。"""

import csv
import io
import math
import re
from datetime import datetime, time
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from analytics.aqi import aqi_level, compute_aqi
from datahub.models import AirQualityRecord, Bulletin, City, SyncLog

INDEX = "https://www.mee.gov.cn/hjzl/dqhj/qgkqzlzk/"
FIELDS = {
    "PM2.5": "pm2_5",
    "PM10": "pm10",
    "SO2": "so2",
    "O3": "o3",
    "CO": "co",
    "NO2": "no2",
    "AQI": "aqi",
}


def download(url):
    response = requests.get(url, timeout=(6, 20))
    response.raise_for_status()
    return response.content.decode("utf-8-sig")


def crawl():
    index = BeautifulSoup(download(INDEX), "html.parser")
    for link in index.select("a[href]"):
        title = link.get_text(strip=True)
        url = urljoin(INDEX, link["href"])
        stamp = re.fullmatch(r"https://www\.mee\.gov\.cn/[\w/]+/t(\d{8})_\d+\.shtml", url)
        if stamp and "全国环境空气质量状况" in title:
            doc = BeautifulSoup(download(url), "html.parser")
            text = re.sub(r"\s+", "", doc.get_text())
            match = re.search(
                r"全国\d+个地级及以上城市PM2\.5平均浓度为([\d.]+).{0,120}?PM10平均浓度为([\d.]+)", text
            )
            if not match:
                raise ValueError("公告结构发生变化，保留上次结果")
            obj, _ = Bulletin.objects.update_or_create(
                url=url,
                defaults={
                    "published": datetime.strptime(stamp[1], "%Y%m%d").date(),
                    "title": title,
                    "pm25": float(match[1]),
                    "pm10": float(match[2]),
                },
            )
            SyncLog.objects.create(source="mee-html", records=1, status="success", message=title)
            return obj
    raise ValueError("未找到环境空气质量公告")


def parse_daily(text, day, cities):
    rows = csv.reader(io.StringIO(text))
    header = next(rows, [])
    if header[:3] != ["date", "hour", "type"]:
        raise ValueError("监测归档格式不匹配")
    columns = [(i, cities[n]) for i, n in enumerate(header) if n in cities]
    values = {}
    for row in rows:
        if len(row) != len(header) or row[0] != day.strftime("%Y%m%d") or row[2] not in FIELDS:
            continue
        hour = int(row[1])
        if not 0 <= hour <= 23:
            continue
        for i, pk in columns:
            try:
                v = float(row[i])
            except ValueError:
                continue
            if math.isfinite(v) and v >= 0:
                values.setdefault((pk, hour), {})[FIELDS[row[2]]] = v
    objects = []
    for (pk, hour), data in values.items():
        aqi = data.pop("aqi", None)
        if aqi is None or not 1 <= aqi <= 500 or not aqi.is_integer():
            continue
        ts = timezone.make_aware(datetime.combine(day, time(hour)))
        primary = compute_aqi(data)["primary_pollutant"] if len(data) == 6 and aqi > 50 else ""
        objects.append(
            AirQualityRecord(
                city_id=pk,
                timestamp=ts,
                source="archive",
                aqi=int(aqi),
                primary_pollutant=primary,
                level=aqi_level(aqi)["level"],
                **data,
            )
        )
    if not objects:
        raise ValueError("归档无可匹配的监测值")
    return objects


def import_day(day):
    url = f"https://quotsoft.net/air/data/china_cities_{day:%Y%m%d}.csv"
    cities = dict(City.objects.filter(is_active=True).values_list("name", "pk"))
    rows = parse_daily(download(url), day, cities)
    with transaction.atomic():
        AirQualityRecord.objects.bulk_create(
            rows,
            batch_size=500,
            update_conflicts=True,
            unique_fields=["city", "timestamp"],
            update_fields=[*FIELDS.values(), "primary_pollutant", "level", "source"],
        )
        SyncLog.objects.create(
            source="archive",
            records=len(rows),
            status="success",
            message=f"{day} · {len(set(o.city_id for o in rows))} 城",
            stats={"url": url},
        )
    cache.clear()
    return len(rows)
