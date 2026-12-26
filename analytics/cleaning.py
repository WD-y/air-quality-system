"""数据清洗与特征处理。

处理流程：去重 → 补齐缺失时次 → 负值/缺失值插补 → 滑动窗口异常值修正 → 输出统计信息。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

AIR_NUMERIC = ["pm2_5", "pm10", "o3", "no2", "so2", "co"]
WEATHER_NUMERIC = ["temperature", "humidity", "pressure", "wind_speed", "wind_direction", "precipitation", "boundary_layer_height"]

# 物理合理区间，超出视为异常
VALID_RANGES = {
    "pm2_5": (0, 1000),
    "pm10": (0, 2000),
    "o3": (0, 1200),
    "no2": (0, 1000),
    "so2": (0, 2000),
    "co": (0, 100),
    "boundary_layer_height": (0, 6000),
    "temperature": (-60, 60),
    "humidity": (0, 100),
    "pressure": (800, 1100),
    "wind_speed": (0, 60),
    "wind_direction": (0, 360),
    "precipitation": (0, 300),
}


def _prepare_frame(rows: list[dict], numeric_columns: list[str]) -> tuple[pd.DataFrame, dict]:
    stats = {"raw": len(rows), "duplicates": 0, "filled_hours": 0, "missing": 0, "outliers": 0}
    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame, stats

    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=False)
    frame["timestamp"] = frame["timestamp"].dt.tz_localize(None)
    before = len(frame)
    frame = frame.drop_duplicates(subset="timestamp").sort_values("timestamp").reset_index(drop=True)
    stats["duplicates"] = before - len(frame)

    for column in numeric_columns:
        if column not in frame.columns:
            frame[column] = np.nan
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    # 补齐缺失时次（按小时重采样），使时间序列连续
    full_index = pd.date_range(frame["timestamp"].min(), frame["timestamp"].max(), freq="h")
    stats["filled_hours"] = max(0, len(full_index) - len(frame))
    frame = frame.set_index("timestamp").reindex(full_index).rename_axis("timestamp").reset_index()

    stats["missing"] = int(frame[numeric_columns].isna().sum().sum())

    # 物理越界值置空
    for column in numeric_columns:
        low, high = VALID_RANGES[column]
        frame.loc[(frame[column] < low) | (frame[column] > high), column] = np.nan

    # 滑动中位数 + MAD 修正极端突刺（保留真实污染过程）
    for column in numeric_columns:
        rolling_median = frame[column].rolling(25, center=True, min_periods=5).median()
        mad = (frame[column] - rolling_median).abs().rolling(25, center=True, min_periods=5).median()
        threshold = (mad * 6).fillna(float("inf"))
        mask = (frame[column] - rolling_median).abs() > threshold
        stats["outliers"] += int(mask.sum())
        frame.loc[mask, column] = rolling_median[mask]

    # 线性插值 + 前后向填充，仍缺失则用中位数
    frame[numeric_columns] = (
        frame[numeric_columns].interpolate(method="linear", limit_direction="both").ffill().bfill()
    )
    frame[numeric_columns] = frame[numeric_columns].fillna(frame[numeric_columns].median())
    return frame, stats


def clean_air_quality(rows: list[dict]) -> tuple[pd.DataFrame, dict]:
    return _prepare_frame(rows, AIR_NUMERIC)


def clean_weather(rows: list[dict]) -> tuple[pd.DataFrame, dict]:
    frame, stats = _prepare_frame(rows, WEATHER_NUMERIC)
    if not frame.empty:
        if "weather_code" in frame.columns:
            frame["weather_code"] = frame["weather_code"].fillna(1).astype(int)
        # 风向做正余弦编码，避免 0°/360° 断裂影响模型
        radians = np.deg2rad(frame["wind_direction"].astype(float))
        frame["wind_dir_sin"] = np.sin(radians)
        frame["wind_dir_cos"] = np.cos(radians)
    return frame, stats
