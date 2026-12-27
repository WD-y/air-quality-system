"""按城市和区县参考点查询北京时间自然日预报。"""

import json
import logging
import re
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

import requests
from django.core.cache import cache
from django.utils import timezone

from datahub.services.open_meteo import fetch_daily_weather

logger = logging.getLogger(__name__)

WEATHER_CODE_TEXT = {
    0: "晴",
    1: "晴间多云",
    2: "多云",
    3: "阴",
    45: "雾",
    48: "雾凇",
    51: "毛毛雨",
    53: "毛毛雨",
    55: "毛毛雨",
    56: "冻毛毛雨",
    57: "冻毛毛雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    66: "冻雨",
    67: "冻雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    77: "米雪",
    80: "阵雨",
    81: "阵雨",
    82: "强阵雨",
    85: "阵雪",
    86: "阵雪",
    95: "雷阵雨",
    96: "雷阵雨伴冰雹",
    99: "雷阵雨伴冰雹",
}

POINTS = json.loads(
    (Path(__file__).resolve().parents[1] / "datahub/data/districts_cn.json").read_text(
        "utf-8"
    )
)
PARENTS = defaultdict(list)
for city_name, districts in POINTS.items():
    for district in districts:
        PARENTS[district].append(city_name)

DAYS = ("今天", "明天", "后天")
DATE_WORD = re.compile(r"大后天|后天|明天|明早|明晚|明日|今天|今晚|今日")
OTHER_TIME = re.compile(
    r"小时|未来|接下来|现在|当前|此刻|昨天|昨日|上周|周末|星期|周[一二三四五六日天]|\d+\s*[年月日天]"
)


def _day(text):
    match = DATE_WORD.search(text)
    if not match:
        return None
    return {"今": 0, "明": 1, "后": 2, "大": 3}[match[0][0]]


def _locations(text, preferred):
    """区县全名优先，重名时用当前城市消歧。"""
    exact = []
    remaining = text
    # 先切开明确的市、县组合，避免将“信阳新县”误读成“阳新县”。
    for parent in sorted(
        (name for name in POINTS if name in text), key=len, reverse=True
    ):
        if any(parent + district in text for district in POINTS[parent]):
            remaining = remaining.replace(parent, parent + " ", 1)
            break
    # “长宁县”包含“宁县”，只保留同一位置上最长的匹配。
    for name in sorted((n for n in PARENTS if n in text), key=len, reverse=True):
        if name in remaining:
            exact.append(name)
            remaining = remaining.replace(name, " ")
    explicit = []
    for name in sorted((c for c in POINTS if c in remaining), key=len, reverse=True):
        if name in remaining:
            explicit.append(name)
            remaining = remaining.replace(name + "市", " ").replace(name, " ")
    if len(explicit) > 1:
        raise ValueError("请一次指定一座城市查询区县预报。")
    city = explicit[0] if explicit else preferred
    if exact:
        matches = set(PARENTS[exact[0]]).intersection(
            *(PARENTS[name] for name in exact[1:])
        )
        if city not in matches:
            if not explicit and len(matches) == 1:
                city = next(iter(matches))
            elif matches and not explicit:
                raise ValueError(
                    "有多个同名区县，请写明所在城市，例如"
                    + "、".join(sorted(matches)[:4])
                    + "。"
                )
            else:
                raise ValueError("未能匹配城市和区县，请核对地名后再查。")
    points = POINTS.get(city, {})
    selected = exact or [
        name
        for name in points
        if len(name) >= 3 and name[-1] in "区县市旗" and name[:-1] in remaining
    ]
    rest = remaining.replace(city + "市", "").replace(city, "")
    rest = re.sub(
        r"区县|各县|各区|全市|市区|城区|地区|县区|哪个区|哪个县|城市", "", rest
    )
    if re.search(r"[\u4e00-\u9fff]{1,8}[县区镇乡旗市]", rest):
        raise ValueError(
            f"未能确认该地点的独立预报参考点。可以查询{city}各区县天气，或输入具体的区县全名。"
        )
    return city, selected


def lookup(question, city, previous=()):
    """同一轮天气追问继承地点和日期，显式指定的新地点优先。"""
    if _day(question) is None and OTHER_TIME.search(question):
        return None
    place, selected, offset = city.name, [], 0
    for text in [*previous, question]:
        try:
            new_place, requested = _locations(text, place)
        except ValueError:
            if text == question:
                raise
            continue
        if (
            requested
            or new_place != place
            or re.search("全市|区县|各区|各县|哪个区|哪个县", text)
            or new_place in text
        ):
            selected = requested
        place = new_place
        if (day_offset := _day(text)) is not None:
            offset = day_offset
    day = timezone.localdate() + timedelta(days=offset)
    label = DAYS[offset] if offset < len(DAYS) else "大后天"
    points = POINTS.get(place)
    if not points:
        if place != city.name or re.search("区县|各区|各县", question):
            raise ValueError(f"{place}暂无可用的区县参考点。")
        points = {place: [city.latitude, city.longitude]}
    key = f"weather:daily:{place}:{day}"
    data = cache.get(key)
    if data is None:
        try:
            data = fetch_daily_weather(points, day)
        except (requests.RequestException, ValueError) as exc:
            logger.warning("单日预报获取失败 %s %s %s", place, day, type(exc).__name__)
            data = {}
        if data:
            cache.set(key, data, 1800 if len(data) == len(points) else 120)
    rows, missing = [], []
    for name in selected or points:
        entry = data.get(name)
        if not entry:
            missing.append(name)
            continue
        rows.append(
            {
                "name": name,
                "sky": WEATHER_CODE_TEXT.get(entry["code"], "暂无"),
                "low": entry["low"],
                "high": entry["high"],
                "rain": entry["rain"],
                "wind": entry["wind"],
            }
        )
    if not rows:
        where = "、".join(missing) if selected else place
        raise ValueError(f"{where} {day} 的天气预报暂不可用，请稍后再试。")
    return {
        "city": place,
        "day": day.isoformat(),
        "label": label,
        "rows": rows,
        "districts": place in POINTS,
        "missing": missing,
    }


def describe(weather):
    """生成完整文本，供千问解读和非网页客户端使用。"""
    rows = weather["rows"]
    coolest = min(rows, key=lambda r: r["low"])
    warmest = max(rows, key=lambda r: r["high"])
    if len(rows) == 1:
        summary = f"{coolest['name']}{weather['label']}{coolest['sky']}，气温 {coolest['low']}～{coolest['high']}℃。"
    else:
        summary = (
            f"{weather['city']}{weather['label']}，{coolest['name']}最低气温 {coolest['low']}℃，"
            f"{warmest['name']}最高气温 {warmest['high']}℃。"
        )
    lines = [
        f"{weather['city']} {weather['label']}（{weather['day']}，北京时间全天）· Open-Meteo 参考点预报"
    ]
    for row in rows:
        line = f"- {row['name']}　{row['sky']}，{row['low']}～{row['high']}℃"
        if row["rain"] is not None:
            line += f"，降水 {row['rain']} mm"
        if row["wind"] is not None:
            line += f"，最大风速 {row['wind']} m/s"
        lines.append(line)
    if weather["missing"]:
        lines.append("暂无数据的地点有" + "、".join(weather["missing"]) + "。")
    return summary, "\n".join(lines)
