"""空气质量指数（AQI）计算，参照 HJ 633-2012《环境空气质量指数(AQI)技术规定》。"""

from __future__ import annotations

# (浓度限值, IAQI 限值)，浓度单位：CO 为 mg/m³，其余为 μg/m³
IAQI_BREAKPOINTS: dict[str, list[tuple[float, int]]] = {
    "pm2_5": [(0, 0), (35, 50), (75, 100), (115, 150), (150, 200), (250, 300), (350, 400), (500, 500)],
    "pm10": [(0, 0), (50, 50), (150, 100), (250, 150), (350, 200), (420, 300), (500, 400), (600, 500)],
    "so2": [(0, 0), (50, 50), (150, 100), (475, 150), (800, 200), (1600, 300), (2100, 400), (2620, 500)],
    "no2": [(0, 0), (40, 50), (80, 100), (180, 150), (280, 200), (565, 300), (750, 400), (940, 500)],
    "co": [(0, 0), (2, 50), (4, 100), (14, 150), (24, 200), (36, 300), (48, 400), (60, 500)],
    "o3": [(0, 0), (100, 50), (160, 100), (215, 150), (265, 200), (800, 300)],
}

POLLUTANT_LABELS = {
    "pm2_5": "PM2.5",
    "pm10": "PM10",
    "o3": "O₃",
    "no2": "NO₂",
    "so2": "SO₂",
    "co": "CO",
}

LEVELS = [
    (0, 50, "优", "#00e0a4", "空气质量令人满意，可正常户外活动"),
    (51, 100, "良", "#ffd666", "空气质量可接受，极少数敏感人群应减少户外活动"),
    (101, 150, "轻度污染", "#ff9f43", "敏感人群症状轻度加剧，建议减少长时间户外锻炼"),
    (151, 200, "中度污染", "#ff6b6b", "建议减少户外活动，敏感人群避免户外锻炼"),
    (201, 300, "重度污染", "#b37feb", "建议停止户外活动，外出请佩戴口罩"),
    (301, 500, "严重污染", "#ff4d6d", "建议留在室内并关闭门窗，避免户外暴露"),
]


def iaqi(concentration: float | None, pollutant: str) -> float | None:
    """由污染物浓度计算单项空气质量指数 IAQI（线性内插法）。"""
    if concentration is None:
        return None
    if concentration < 0:
        concentration = 0
    points = IAQI_BREAKPOINTS.get(pollutant)
    if not points:
        return None
    upper = points[-1]
    if concentration >= upper[0]:
        return float(upper[1])
    for (c_low, i_low), (c_high, i_high) in zip(points, points[1:]):
        if c_low <= concentration <= c_high:
            return round((i_high - i_low) / (c_high - c_low) * (concentration - c_low) + i_low)
    return 0.0


def aqi_level(aqi_value: float) -> dict:
    """返回 AQI 对应的等级信息。"""
    value = int(round(aqi_value or 0))
    for low, high, name, color, advice in LEVELS:
        if low <= value <= high:
            return {"level": name, "color": color, "advice": advice}
    return {"level": "严重污染", "color": "#ff4d6d", "advice": LEVELS[-1][4]}


def compute_aqi(values: dict[str, float | None]) -> dict:
    """根据六项污染物浓度计算 AQI、首要污染物与等级。

    values 的键为 pm2_5 / pm10 / o3 / no2 / so2 / co（CO 单位 mg/m³）。
    """
    iaqi_values = {
        key: iaqi(values.get(key), key)
        for key in IAQI_BREAKPOINTS
        if values.get(key) is not None
    }
    if not iaqi_values:
        return {"aqi": 0, "primary_pollutant": "", "level": "", "color": "#00e0a4", "iaqi": {}}

    aqi_value = round(max(iaqi_values.values()))
    primary = ""
    if aqi_value > 50:
        primary_key = max(iaqi_values, key=iaqi_values.get)
        primary = POLLUTANT_LABELS[primary_key]
    level_info = aqi_level(aqi_value)
    return {
        "aqi": int(aqi_value),
        "primary_pollutant": primary,
        "level": level_info["level"],
        "color": level_info["color"],
        "iaqi": {POLLUTANT_LABELS[k]: round(v) for k, v in iaqi_values.items()},
    }
