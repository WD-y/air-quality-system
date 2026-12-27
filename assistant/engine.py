"""AI 智能问答：大模型自由问答 + 实时数据检索。

确认额度并配置 LLM_API_KEY 后由大模型回答任何问题，并注入归档和模型估算数据；
未配置时自动降级为本地规则引擎，离线也能回答常见问题。
"""

from __future__ import annotations

import logging
import re

from django.core.cache import cache
from django.utils import timezone

from analytics.aqi import LEVELS
from analytics.services import (
    city_ranking,
    compare,
    correlation,
    data_quality,
    get_city,
    overview,
)
from assistant import llm
from assistant import weather as daily_weather
from assistant.weather import WEATHER_CODE_TEXT
from datahub.models import City, WeatherRecord
from datahub.services.open_meteo import fetch_forecast_weather
from forecast import engine as forecast_engine

logger = logging.getLogger(__name__)

INTENT_KEYWORDS = {
    "knowledge": [
        "是什么",
        "含义",
        "标准",
        "划分",
        "怎么分",
        "等级",
        "多少算",
        "什么意思",
        "政策",
        "法规",
        "新闻",
        "最新",
        "最近",
        "规定",
        "通知",
        "科普",
    ],
    "forecast": [
        "预测",
        "明天",
        "未来",
        "接下来",
        "后天",
        "明早",
        "晚间",
        "会变好",
        "会变差",
        "24小时",
        "48小时",
        "小时预测",
        "走势",
    ],
    "compare": ["排名", "对比", "哪个城市", "哪个地方", "最差", "最好", "比较", "排行"],
    "advice": ["建议", "防护", "口罩", "运动", "跑步", "出行", "户外", "要不要", "能出门", "注意"],
    "cause": ["为什么", "原因", "影响", "相关", "气象", "风", "湿度", "降雨", "扩散", "成因"],
    "status": ["现在", "当前", "实时", "今天", "此刻", "怎么样", "空气质量", "aqi", "污染"],
    "data": ["数据量", "同步", "采集", "多少条", "数据来源", "数据质量", "记录数"],
}

SUGGESTIONS = {
    "status": ["未来 24 小时空气质量如何？", "当前首要污染物是什么？", "各城市空气质量排名"],
    "forecast": ["未来 24 小时的 AQI 走势", "明天适合户外运动吗？", "哪个城市空气质量最好？"],
    "compare": ["北京现在空气质量怎么样？", "各城市污染等级分布", "气象条件如何影响 AQI？"],
    "advice": ["当前首要污染物是什么？", "未来 24 小时空气质量预测", "AQI 等级是怎么划分的？"],
    "cause": ["AQI 与气象要素的相关性", "当前空气质量如何？", "哪个城市污染最重？"],
    "knowledge": ["当前 AQI 是多少？", "轻度污染有什么建议？", "未来 24 小时预测"],
    "data": ["数据采集流程是怎样的？", "当前空气质量如何？", "未来 24 小时预测"],
    "general": ["当前空气质量怎么样？", "未来 24 小时预测", "各城市空气质量排名"],
}


INTENT_WEIGHTS = {"forecast": 1.6, "compare": 3.0, "cause": 2.0, "knowledge": 1.4}


def detect_intent(question: str) -> str:
    text = question.lower()
    scores = {}
    for intent, words in INTENT_KEYWORDS.items():
        score = sum(len(word) for word in words if word.lower() in text)
        scores[intent] = score * INTENT_WEIGHTS.get(intent, 1)
    if not any(scores.values()):
        return "general"
    return max(scores, key=scores.get)


def extract_cities(question: str, default: City) -> list[City]:
    names = [city.name for city in City.objects.filter(is_active=True)]
    matched = [name for name in names if name in question]
    cities = [get_city(name) for name in matched]
    if not cities:
        province_hits = [
            city
            for city in City.objects.filter(is_active=True)
            if city.province and city.province[:2] in question
        ]
        cities = province_hits
    if not cities:
        cities = [default]
    return cities


def answer(question, city_name=None, history=None, *, audience="普通市民", stream=False):
    question = (question or "").strip()
    if not question:
        return {
            "answer": "请输入你想了解的问题，例如「北京现在空气质量怎么样？」",
            "intent": "general",
            "suggestions": SUGGESTIONS["general"],
        }

    default_city = get_city(city_name)
    cities = extract_cities(question, default_city)
    if not any(c.name in question for c in cities) and re.search(
        r"^(那|再|它|这|换成|未来|明天|昨天)", question
    ):
        for msg in reversed(history or []):
            if msg.get("role") == "user":
                cities = extract_cities(msg["text"], default_city)
                break
    city = cities[0]
    previous = _weather_history(history)
    follow_up = previous and WEATHER_FOLLOW_UP.fullmatch(question)
    ranking = any(word in question for word in TEMP_RANK_HINTS)
    if (_weather_only(question) or follow_up) and not (
        ranking and not re.search("区县|各区|各县|哪个区|哪个县|明天|后天", question)
    ):
        try:
            preferred = default_city if city.name in daily_weather.POINTS else city
            forecast = daily_weather.lookup(question, preferred, previous)
        except ValueError as exc:
            return {"answer": str(exc), "intent": "weather", "chart": None, "engine": "本地数据引擎"}
        if forecast:
            return _daily_answer(question, forecast, history, stream)

    intent = detect_intent(question)
    duration = re.search(r"(\d{1,3})\s*天", question)
    if duration or len(cities) > 1 and any(x in question for x in ("对比", "比较", "趋势")):
        intent = "compare"

    if "明天" in question and intent == "advice":
        intent = "forecast"
    rank_text, rank_chart = "", None
    if ranking:
        rank_text, rank_chart = _temperature_rank_answer(question)
        intent = "status"

    # 不用默认城市的数据回答未识别的地点。
    unmatched = ""
    if intent in {"status", "forecast", "advice", "cause", "compare"}:
        unmatched = _unmatched_place(question, cities)
        if unmatched:
            intent = "knowledge"
            cities = [city]

    try:
        if rank_text:
            text, chart = rank_text, rank_chart
        elif intent == "knowledge":
            text, chart = _knowledge_answer()
        elif intent == "compare":
            if duration or len(cities) > 1:
                days = max(1, min(int(duration[1]), 90)) if duration else 7
                key = (
                    "pm2_5"
                    if "pm2.5" in question.lower()
                    else ("pm10" if "pm10" in question.lower() else "aqi")
                )
                series = compare([c.name for c in cities[:6]], days * 24)["series"]
                if not series:
                    raise ValueError("选中城市无可用数据")
                times = sorted(set(t for item in series for t in item["times"]))
                chart = {"type": "trend", "times": times, "series": []}
                lines = [f"**近 {days} 天 {key.upper().replace('_', '.')} 对比**（有效小时均值）"]
                for item in series:
                    mapping = dict(zip(item["times"], item[key]))
                    values = [v for v in mapping.values() if v is not None]
                    if not values:
                        continue
                    lines.append(f"- {item['city']}：{sum(values) / len(values):.1f}（{len(values)} 小时）")
                    chart["series"].append({"name": item["city"], "data": [mapping.get(t) for t in times]})
                lines.append(f"截至 {times[-1]}，归档与模型估算。")
                text = "\n".join(lines)
            else:
                text, chart = _compare_answer(cities)
        elif intent == "forecast":
            text, chart = _forecast_answer(city)
        elif intent == "advice":
            text, chart = _advice_answer(city)
        elif intent == "cause":
            text, chart = _cause_answer(city)
        elif intent == "data":
            text, chart = _data_answer(city)
        elif intent == "status":
            text, chart = _status_answer(city)
        else:
            text, chart = _status_answer(city)
        if intent in {"forecast", "advice"}:
            group = "关注老人" if "老人" in question else "关注儿童" if "儿童" in question else audience
            if group != "普通市民":
                text += f"\n**{group}**：请关注空气质量等级变化，污染时优先减少长时间、高强度户外活动。"
        if intent in {"knowledge", "general"}:
            # 通用知识/闲聊类问题不附带监测趋势图，避免答非所问
            chart = None
        if chart and not rank_text and _weather_only(question):
            # 纯天气咨询（防晒、带伞、气温）不附带 AQI 趋势图
            chart = None
    except Exception:
        logger.exception("智能问答处理失败")
        return {
            "answer": "暂无可用数据，请检查城市和数据更新时间。",
            "intent": intent,
            "suggestions": SUGGESTIONS["general"],
            "chart": None,
        }

    if _weather_only(question) and not unmatched and not rank_text:
        text = _weather_forecast_text(city, question) or _status_answer(city)[0]
        chart = None
    if unmatched:
        text = f"暂时无法核实「{unmatched}」的数据，请选择已接入的城市。"
    if llm.is_configured() and stream and not unmatched:
        context = text if intent not in {"knowledge", "general"} else ""
        if _weather_only(question):
            context = text
        return {
            "answer": text,
            "intent": intent,
            "city": city.name,
            "chart": chart,
            "suggestions": SUGGESTIONS.get(intent, []),
            "engine": llm.model_name(),
            "prompt": _messages(question, context, history or []),
        }
    if llm.is_configured() and not unmatched:
        if intent in {"knowledge", "general"}:
            context = ""
        else:
            context = _data_context(city, cities, intent, text, question)
        reply, error = _llm_answer(
            question,
            context,
            history or [],
            search=intent in {"knowledge", "general"} or bool(rank_text),
        )
        if reply:
            return {
                "answer": reply,
                "intent": intent,
                "city": city.name,
                "chart": chart,
                "suggestions": SUGGESTIONS.get(intent, SUGGESTIONS["general"]),
                "engine": f"{llm.model_name()} 大模型",
            }
        engine = "本地规则引擎（大模型调用失败）"
        text = f"在线模型暂不可用，以下为本地数据引擎的回答：\n{text}"
    else:
        engine = "本地数据引擎"

    return {
        "answer": text,
        "intent": intent,
        "city": city.name,
        "chart": chart,
        "suggestions": SUGGESTIONS.get(intent, SUGGESTIONS["general"]),
        "engine": engine,
    }


def _status_answer(city: City) -> tuple[str, dict | None]:
    data = overview(city, 72)
    current = data["current"]
    summary = data["summary"]
    pollutants = [item for item in data["pollutants"] if item["value"] is not None]
    worst = max(pollutants, key=lambda item: item["ratio"] or 0) if pollutants else None
    if current["delta"] is None:
        current = dict(current, delta=0)
    trend_word = "上升" if current["delta"] > 3 else ("下降" if current["delta"] < -3 else "基本持平")

    lines = [
        f"{city.name}数据截至（{current['time']}）AQI 为 {current['aqi']}，空气质量等级为「{current['level']}」，首要污染物为 {current['primary_pollutant']}。",
        f"与 24 小时前相比 AQI {trend_word} {abs(current['delta'])}，近 24 小时平均 AQI {summary['avg_aqi']}，波动区间 {summary['min_aqi']}~{summary['max_aqi']}。",
    ]
    if data["current"]["delta"] is None:
        lines[1] = "缺少昨天同时刻记录，无法比较。"
    if worst:
        lines.append(
            f"六项污染物中 {worst['name']} 占标率最高（{worst['ratio']}%，浓度 {worst['value']} {worst['unit']}）。"
        )
    weather = data.get("weather") or {}
    if weather:
        lines.append(
            f"同期气象条件：气温 {weather.get('temperature')}℃、相对湿度 {weather.get('humidity')}%、"
            f"风速 {weather.get('wind_speed')} m/s、降水 {weather.get('precipitation')} mm。"
        )
    lines.append(f"健康提示：{current['advice']}。")
    return "\n".join(lines), {
        "type": "trend",
        "times": data["trend"]["times"][-48:],
        "series": [
            {"name": "AQI", "data": data["trend"]["aqi"][-48:]},
            {"name": "PM2.5", "data": data["trend"]["pm2_5"][-48:]},
        ],
    }


def _forecast_answer(city: City) -> tuple[str, dict | None]:
    result = forecast_engine.predict(city, 24)
    forecast_data = result["forecast"]
    peak = forecast_data["peak_level"]
    model = result["model"]
    text = (
        f"{city.name}未来 24 小时 AQI 预测：平均 {forecast_data['avg']}，峰值 {forecast_data['peak']}，"
        f"预计出现在 {forecast_data['times'][forecast_data['aqi'].index(forecast_data['peak'])]}，"
        f"对应等级「{peak['level']}」。{peak['advice']}。\n"
        f"预测模型为{model['algorithm']}，平均绝对误差 MAE={model['mae']}，"
        f"相比持续性基线误差降低 {model['improvement']}%，训练样本 {model['samples']} 条。"
    )
    text = f"以 {result['origin']} 为起点。" + text
    if result["stale"]:
        text = "数据已过时，仅作历史演示。" + text
    elif not model.get("id"):
        text = text.split("，平均绝对误差")[0] + "。缺少模型或近期输入，本次沿用当前值。"
    elif model["improvement"] == "—" or model["improvement"] <= 0:
        text += " 该方法在测试中未优于持续性基线，暂不推荐具体时段。"
    else:
        hours = [
            (x, t) for t, x in zip(forecast_data["times"], forecast_data["aqi"]) if 7 <= int(t[6:8]) <= 20
        ]
        if len(set(x for x, t in hours)) > 1:
            x, t = min(hours)
            text += f"\n预测较低的日间时段为 {t}（AQI {x}），仅作出行参考。"
    return text, {
        "type": "forecast",
        "actual": result["actual"],
        "forecast": forecast_data,
    }


def _compare_answer(cities: list[City]) -> tuple[str, dict | None]:
    if len(cities) > 1:
        data = [overview(city, 24) for city in cities]
        data.sort(key=lambda item: item["current"]["aqi"])
        parts = [
            f"{item['city']['name']} AQI {item['current']['aqi']}（{item['current']['level']}）"
            for item in data
        ]
        best, worst = data[0], data[-1]
        text = (
            f"对比结果：{'、'.join(parts)}。\n"
            f"其中 {best['city']['name']} 空气质量最好，{worst['city']['name']} 相对最差，"
            f"两者 AQI 相差 {worst['current']['aqi'] - best['current']['aqi']}。"
        )
        chart = {
            "type": "bar",
            "names": [item["city"]["name"] for item in data],
            "values": [item["current"]["aqi"] for item in data],
        }
    else:
        ranking = city_ranking()
        if not ranking:
            return "暂无城市监测数据，请先同步数据。", None
        best, worst = ranking[0], ranking[-1]
        if len(ranking) <= 12:
            shown = list(enumerate(ranking, 1))
        else:
            shown = list(enumerate(ranking[:8], 1)) + list(enumerate(ranking[-4:], len(ranking) - 3))
        lines = [f"近 24 小时全国 {len(ranking)} 个城市空气质量排名（AQI 由低到高）："]
        lines += [f"{index}. {item['city']} AQI {item['aqi']}（{item['level']}）" for index, item in shown]
        if len(ranking) > 12:
            lines.append("（此处展示最好 8 个与最差 4 个，完整排名见总览大屏）")
        lines.append(
            f"空气质量最好的是 {best['city']}（AQI {best['aqi']}），最差的是 {worst['city']}（AQI {worst['aqi']}）。"
        )
        text = "\n".join(lines)
        chart = {
            "type": "bar",
            "names": [item["city"] for _, item in shown],
            "values": [item["aqi"] for _, item in shown],
        }
    return text, chart


def _advice_answer(city: City) -> tuple[str, dict | None]:
    data = overview(city, 24)
    current = data["current"]
    level = current["level"]
    groups = {
        "优": "适合各类户外活动，可开窗通风。",
        "良": "一般人群可正常活动，极少数异常敏感人群应减少户外活动。",
        "轻度污染": "儿童、老年人及心脏病、呼吸系统疾病患者应减少长时间、高强度的户外锻炼。",
        "中度污染": "敏感人群应避免户外活动，一般人群适量减少户外运动。",
        "重度污染": "建议停止户外运动，外出佩戴口罩，关闭门窗。",
        "严重污染": "尽量留在室内，避免体力消耗，必须外出时佩戴防护口罩。",
    }
    text = (
        f"{city.name}当前 AQI {current['aqi']}，等级「{level}」，首要污染物 {current['primary_pollutant']}。\n"
        f"出行建议：{groups.get(level, current['advice'])}\n"
        f"参考提示：{current['advice']}。"
    )
    return text, None


def _cause_answer(city: City) -> tuple[str, dict | None]:
    result = correlation(city, 30)
    weather = overview(city, 24).get("weather") or {}
    lines = [f"基于 {city.name} 近 30 天 {result['samples']} 组小时数据的相关性分析："]
    lines += [f"- {item}" for item in result["insights"]]
    if weather:
        lines.append(
            f"当前风速 {weather.get('wind_speed')} m/s、湿度 {weather.get('humidity')}%，"
            f"{'有利于污染物扩散' if (weather.get('wind_speed') or 0) >= 3 else '风速较小，污染物易累积'}。"
        )
    lines.append(
        "污染物浓度还受机动车排放、工业排放、区域传输和边界层高度等因素影响，相关性仅反映统计规律。"
    )
    return "\n".join(lines), {"type": "correlation", "labels": result["labels"], "values": result["values"]}


def _knowledge_answer() -> tuple[str, dict | None]:
    lines = ["AQI（空气质量指数）按 HJ 633—2026 将空气污染程度划分为六级："]
    for low, high, name, _color, advice in LEVELS:
        lines.append(f"- {max(1, low)}~{high}：{name}。{advice}。")
    lines.append(
        "AQI 由 PM2.5、PM10、O₃、NO₂、SO₂、CO 六项污染物的 IAQI 取最大值得到，AQI 大于 50 时最高的污染物即首要污染物。"
    )
    return "\n".join(lines), None


def _data_answer(city: City) -> tuple[str, dict | None]:
    quality = data_quality(city, 30)
    latest = quality["latest_sync"]
    text = (
        f"{city.name}近 30 天共存储 {quality['air_records']} 条空气质量记录与 {quality['weather_records']} 条气象记录，"
        f"数据完整率约 {quality['completeness']}%。\n"
        f"最近一次同步：{latest['time'] or '暂无记录'}，状态 {latest['status']}，来源 {latest['source']}，写入 {latest['records']} 条。\n"
        "数据流程：Open-Meteo 公开接口抓取 → 去重与缺失时次补齐 → 负值/突刺清洗 → 计算 AQI → SQLite 入库。"
    )
    return text, None


SYSTEM_PROMPT = (
    "你是 晴知 城市空气质量智能助手，一个可以回答任何问题的中文 AI 助手。\n"
    "回答规则：\n"
    "1. 只要【实时数据】中能找到答案（空气质量、污染物、气象、城市排名、趋势、健康建议），"
    "必须严格依据其中的数字回答，不要编造或改动数据。\n"
    "2. 数据中没有覆盖的内容（其他城市、污染成因原理、政策法规、生活常识、闲聊等），"
    "用你的通用知识自然回答；若涉及某城市但数据里没有，明确说明「该城市尚未接入监测库，"
    "可在顶栏「添加地点」后查询」。\n"
    "3. 回答简洁专业，中文输出，可用短段落或 2-4 条要点，可使用 Markdown 加粗和列表。\n"
    "4. 不要提及「实时数据」「系统检索结论」等内部结构；如果本次没有提供数据，"
    "就完全不要提数据，直接回答。\n"
    "5. 未开启联网搜索，不得声称已查询网络。"
)


FORECAST_HINTS = (
    "明天",
    "后天",
    "未来",
    "预报",
    "天气",
    "气温",
    "降雨",
    "下雨",
    "降水",
    "紫外",
    "伞",
    "穿",
    "出行",
    "旅游",
    "跑步",
    "运动",
    "洗车",
    "周末",
    "晾",
)

# 问题只关注天气与生活建议、不涉及空气质量时，不附带 AQI 趋势图
WEATHER_FOCUS = (
    "天气",
    "气温",
    "温度",
    "防晒",
    "紫外",
    "下雨",
    "降雨",
    "降水",
    "下雪",
    "带伞",
    "冷不冷",
    "热不热",
    "冷",
    "热",
    "温度",
    "暖和",
    "凉",
    "寒",
    "低温",
    "高温",
    "体感",
)
AIR_FOCUS = ("空气", "AQI", "aqi", "污染", "雾霾", "PM2.5", "pm2.5", "PM10", "pm10")


WEATHER_FOLLOW_UP = re.compile(
    r"(?:那|那么|再看|换成)?(?:[\u4e00-\u9fff]{1,10}[区县旗市]|明天|后天|今天|各区县)(?:呢|怎么样)?[？?。]?"
)


def _weather_history(history):
    previous = []
    for msg in reversed(history or []):
        if msg.get("role") != "user":
            continue
        text = msg["text"].strip()
        if _weather_only(text):
            return [text, *reversed(previous)]
        if not WEATHER_FOLLOW_UP.fullmatch(text):
            break
        previous.append(text)
    return []


def _daily_answer(question, forecast, history, stream):
    summary, details = daily_weather.describe(forecast)
    payload = {
        "intent": "weather",
        "city": forecast["city"],
        "weather": forecast,
        "chart": None,
        "answer": summary,
        "engine": "本地数据引擎",
        "suggestions": ["哪个区县最冷？", "后天各区县天气怎么样？", "当前空气质量怎么样？"],
    }
    if llm.is_configured():
        messages = _messages(question, details, history)
        messages[0]["content"] += (
            "\n本次为北京时间自然日天气查询。仅依据本轮 Open-Meteo 参考点数据，用一两句话"
            "点出具体区县的温差或降水特点，单个地点就只回答该地点。下方自动展示明细，勿重复列出。"
            "不得引用历史预报、城市 AQI、未提供的现象或气象台公告。"
        )
        if stream:
            payload.update(prompt=messages, engine=llm.model_name())
            return payload
        try:
            reply = llm.chat(messages)
            if reply:
                payload.update(answer=reply, engine=llm.model_name())
        except llm.LLMError:
            logger.warning("在线天气解读暂不可用，使用参考点预报")
    if not stream:
        payload["answer"] += "\n" + details
    return payload


def _weather_only(question: str) -> bool:
    return any(word in question for word in WEATHER_FOCUS) and not any(
        word in question for word in AIR_FOCUS
    )


PLACE_PATTERN = re.compile(r"([\u4e00-\u9fa5]{1,6}?)(?:市|县|区|镇|乡|旗|盟|州)")
PLACE_STOPWORDS = {
    "市",
    "区",
    "县",
    "城",
    "镇",
    "这",
    "那",
    "哪",
    "该",
    "本",
    "全",
    "地",
    "园",
    "矿",
    "社",
    "这个",
    "那个",
    "哪个",
    "每个",
    "整个",
    "全市",
    "全区",
    "全县",
    "本市",
    "该市",
    "该县",
    "该区",
    "城区",
    "郊区",
    "山区",
    "市区",
    "山区",
}


TEMP_RANK_HINTS = (
    "最冷",
    "最热",
    "气温最高",
    "气温最低",
    "温度最高",
    "温度最低",
    "哪里冷",
    "哪里热",
    "最凉",
    "最暖和",
)


def _temperature_rank_answer(question: str) -> tuple[str, dict | None]:
    """同一时刻的气温排行。"""
    cold = any(word in question for word in ("最冷", "最低", "最凉", "哪里冷"))
    records = WeatherRecord.objects.filter(
        source="open-meteo", city__is_active=True, temperature__isnull=False
    )
    stamp = records.order_by("-timestamp").values_list("timestamp", flat=True).first()
    rows = [
        (name, round(temp, 1), stamp)
        for name, temp in records.filter(timestamp=stamp).values_list("city__name", "temperature")
    ]
    if not rows:
        return "暂无气象数据，请等待数据更新。", None
    rows.sort(key=lambda item: item[1], reverse=not cold)
    top = rows[:8]
    label = "最低" if cold else "最高"
    lines = [f"全国 {len(rows)} 个监测城市当前气温{label}的 8 个城市："]
    lines += [f"- {name}：{temp}℃" for name, temp, _ in top]
    latest = timezone.localtime(top[0][2]).strftime("%Y-%m-%d %H:%M")
    lines.append(f"数据时间：{latest}（同一时次估算）")
    chart = {"type": "bar", "names": [item[0] for item in top], "values": [item[1] for item in top]}
    return "\n".join(lines), chart


def _unmatched_place(question: str, cities: list[City]) -> str:
    """找出问题里本地监测库没有的地名（县、区、镇等），用于联网检索兜底。"""
    if any(city.name in question for city in cities):
        return ""
    for match in PLACE_PATTERN.finditer(question):
        if match.group(1) in PLACE_STOPWORDS:
            continue
        return match.group(0)
    return ""


def _weather_forecast_text(city: City, question: str) -> str:
    """按需拉取未来 24 小时气象预报，缓存 30 分钟；失败时静默跳过，不影响问答。"""
    if not any(word in question for word in FORECAST_HINTS):
        return ""
    cache_key = f"assistant:forecast:{city.id}:{timezone.localtime():%Y%m%d%H}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    try:
        rows = fetch_forecast_weather(city, hours=24, timeout=6)
    except Exception as exc:  # noqa: BLE001 - 网络异常不应影响问答
        logger.info("天气预报获取失败：%s", exc)
        return ""
    temperatures = [row["temperature"] for row in rows if row.get("temperature") is not None]
    winds = [row["wind_speed"] for row in rows if row.get("wind_speed") is not None]
    if not temperatures or not winds:
        return ""
    precipitation = [row.get("precipitation") or 0 for row in rows]
    names: list[str] = []
    for row in rows:
        code = row.get("weather_code")
        name = WEATHER_CODE_TEXT.get(code) if code is not None else None
        if name and name not in names:
            names.append(name)
    text = (
        f"未来 24 小时气象预报（{rows[0]['timestamp']:%m-%d %H:%M} ~ {rows[-1]['timestamp']:%m-%d %H:%M}，Open-Meteo 在线预报）："
        f"气温 {min(temperatures):.1f}~{max(temperatures):.1f}℃，"
        f"降水合计 {sum(precipitation):.1f}mm（单小时最大 {max(precipitation):.1f}mm），"
        f"风速 {min(winds):.1f}~{max(winds):.1f} m/s，"
        f"天气现象：{'、'.join(names) or '未知'}。"
    )
    cache.set(cache_key, text, 1800)
    return text


def _data_context(city: City, cities: list[City], intent: str, draft: str, question: str = "") -> str:
    """拼装注入给大模型的事实上下文，避免模型凭空编造监测数据。"""
    data = overview(city, 72)
    current = data["current"]
    summary = data["summary"]
    weather = data["weather"] or {}
    pollutants = "、".join(
        f"{item['name']} {item['value']}{item['unit']}（占标 {item['ratio']}%）"
        for item in data["pollutants"]
        if item["value"] is not None
    )
    weather_text = "、".join(
        f"{label} {weather[key]}{unit}"
        for key, label, unit in [
            ("temperature", "气温", "℃"),
            ("humidity", "相对湿度", "%"),
            ("pressure", "气压", "hPa"),
            ("wind_speed", "风速", "m/s"),
            ("precipitation", "降水", "mm"),
            ("boundary_layer_height", "边界层高度", "m"),
        ]
        if weather.get(key) is not None
    )
    ranking = data.get("ranking") or []
    ranking_text = "、".join(f"{item['city']} {item['aqi']}" for item in ranking[:10])
    worst_text = (
        "、".join(f"{item['city']} {item['aqi']}" for item in ranking[-5:]) if len(ranking) > 10 else ""
    )

    mentioned = "、".join(item.name for item in cities)
    now = timezone.localtime()
    lines = [
        f"当前北京时间：{now:%Y-%m-%d %H:%M}",
        f"当前城市：{city.name}（{city.province or '中国'}），数据最新监测时间 {current['time']}；"
        "若数据时间早于当前时间，说明数据尚未同步，回答涉及“今天/明天”时必须先说明数据截止时间",
        f"实时 AQI：{current['aqi']}（{current['level']}），首要污染物：{current['primary_pollutant']}，"
        f"较 24 小时前变化：{current['delta']}",
        f"六项污染物：{pollutants}",
        f"气象条件：{weather_text}",
        f"近 24 小时：AQI 均值 {summary['avg_aqi']}，最高 {summary['max_aqi']}，最低 {summary['min_aqi']}，"
        f"近 7 天优良小时数 {summary['good_hours']}/{summary['records_7d']}",
        f"全国排名（近 24 小时 AQI 由低到高，共 {len(ranking)} 个城市）：最好 {ranking_text}"
        + (f"；最差 {worst_text}" if worst_text else ""),
    ]
    if mentioned:
        lines.append(f"用户本次提到的城市：{mentioned}")
    if intent == "forecast":
        lines.append("预测来源和测试表现见系统检索结论。")
    forecast_text = _weather_forecast_text(city, question)
    if forecast_text:
        lines.append(forecast_text)
    lines.append(f"系统数据检索结论（可直接引用）：{draft}")
    return "\n".join(lines)


def _messages(question, context, history):
    """调用大模型自由回答，返回 (回答, 错误原因)；失败时回答为空串由调用方回退。"""
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    for item in (history or [])[-8:]:
        text = (item.get("text") or "").strip()
        if not text:
            continue
        role = "user" if item.get("role") == "user" else "assistant"
        messages.append({"role": role, "content": text[:600]})
    prompt = f"【实时数据】\n{context}\n\n【用户问题】\n{question}" if context else question
    messages.append({"role": "user", "content": prompt})
    return messages


def _llm_answer(question, context, history, search=False):
    try:
        return llm.chat(_messages(question, context, history), search=search), ""
    except llm.LLMError as exc:
        logger.warning("大模型回答失败，回退本地规则引擎：%s", exc)
        return "", str(exc)
