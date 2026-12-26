"""地名解析与按需接入：支持全国任意城市、区县乃至乡镇。

数据源与预置城市相同，均为 Open-Meteo：地理编码接口把地名解析为经纬度，
空气质量/气象接口再按坐标取该点的小时级数据并入库。
"""

from __future__ import annotations

import logging

import requests
from django.conf import settings

from datahub.models import City
from datahub.services.importer import import_city

logger = logging.getLogger(__name__)

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"

# 地理编码接口返回的省级名称有时是简称（如“四川”），统一补全为官方全称，
# 否则按省分组时会出现“四川”和“四川省”两个同名分组。
PROVINCE_ALIASES = {
    "北京": "北京市", "天津": "天津市", "上海": "上海市", "重庆": "重庆市",
    "河北": "河北省", "山西": "山西省", "辽宁": "辽宁省", "吉林": "吉林省",
    "黑龙江": "黑龙江省", "江苏": "江苏省", "浙江": "浙江省", "安徽": "安徽省",
    "福建": "福建省", "江西": "江西省", "山东": "山东省", "河南": "河南省",
    "湖北": "湖北省", "湖南": "湖南省", "广东": "广东省", "海南": "海南省",
    "四川": "四川省", "贵州": "贵州省", "云南": "云南省", "陕西": "陕西省",
    "甘肃": "甘肃省", "青海": "青海省", "台湾": "台湾省",
    "内蒙古": "内蒙古自治区", "广西": "广西壮族自治区", "西藏": "西藏自治区",
    "宁夏": "宁夏回族自治区", "新疆": "新疆维吾尔自治区",
    "香港": "香港特别行政区", "澳门": "澳门特别行政区",
}


def normalize_province(value: str) -> str:
    name = (value or "").strip()
    return PROVINCE_ALIASES.get(name, name)


def search_places(query: str, limit: int = 8) -> list[dict]:
    """按关键词检索中国境内的地点，返回名称、行政层级与经纬度。"""
    keyword = (query or "").strip()
    if len(keyword) < 2:
        return []
    timeout = settings.DATA_SOURCE.get("timeout", 20)
    try:
        response = requests.get(
            GEOCODE_URL,
            params={
                "name": keyword,
                "count": limit,
                "language": "zh",
                "countryCode": "CN",
                "format": "json",
            },
            timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:  # 网络异常时返回空列表，由前端提示
        logger.warning("地名解析失败 %s: %s", keyword, exc)
        return []

    places = []
    for item in payload.get("results") or []:
        if item.get("country_code") and item["country_code"] != "CN":
            continue
        province = normalize_province(item.get("admin1") or "")
        district = item.get("admin2") or item.get("admin3") or ""
        label = " · ".join(part for part in (province, district, item.get("name")) if part)
        places.append(
            {
                "name": item.get("name") or keyword,
                "province": province,
                "district": district,
                "latitude": round(float(item.get("latitude") or 0), 4),
                "longitude": round(float(item.get("longitude") or 0), 4),
                "label": label,
            }
        )
    return places


def _location_code(latitude: float, longitude: float) -> str:
    """按坐标生成定长唯一代码，满足 City.code 的 16 字符限制。"""
    return f"loc{int(round(latitude * 100)):+06d}{int(round(longitude * 100)):+07d}"


def adopt_place(
    name: str,
    latitude,
    longitude,
    province: str = "",
    days: int = 60,
    refresh: bool = False,
) -> dict:
    """将地点接入监测库：不存在则创建城市并立即采集数据。"""
    name = (name or "").strip()
    if not name:
        raise ValueError("地点名称不能为空")
    try:
        latitude = float(latitude)
        longitude = float(longitude)
    except (TypeError, ValueError):
        raise ValueError("经纬度不合法")
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError("经纬度超出范围")

    code = _location_code(latitude, longitude)
    city = City.objects.filter(name=name).first() or City.objects.filter(code=code).first()
    created = False
    if city is None:
        city = City.objects.create(
            name=name,
            code=code,
            province=normalize_province(province)[:32],
            latitude=latitude,
            longitude=longitude,
        )
        created = True

    result = None
    if not city.is_active:
        city.is_active = True
        city.save(update_fields=["is_active"])
        refresh = True
    if created or refresh:
        result = import_city(city, days=days, allow_network=True)
    return {"city": city, "created": created, "result": result}
