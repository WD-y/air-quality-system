"""按小时构造特征，时间留出验证、测试，并保留逐步长误差。"""

from __future__ import annotations

import logging
import time
from datetime import timedelta
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from sklearn.ensemble import (
    GradientBoostingRegressor,
    HistGradientBoostingRegressor,
    RandomForestRegressor,
)
from sklearn.metrics import r2_score
from threadpoolctl import threadpool_limits

from analytics.aqi import aqi_level
from analytics.services import air_frame, city_latest_time, weather_frame
from datahub.models import City
from forecast.models import ForecastModel, Prediction

logger = logging.getLogger(__name__)

BASE_FEATURES = [
    "aqi",
    "pm2_5",
    "pm10",
    "o3",
    "no2",
    "so2",
    "co",
    "temperature",
    "humidity",
    "pressure",
    "wind_speed",
    "wind_dir_sin",
    "wind_dir_cos",
    "precipitation",
    "boundary_layer_height",
    "aqi_lag1",
    "aqi_lag2",
    "aqi_lag3",
    "aqi_lag6",
    "aqi_lag12",
    "aqi_lag24",
    "aqi_lag48",
    "pm25_lag1",
    "pm25_lag6",
    "pm25_lag24",
    "aqi_roll6",
    "aqi_roll24",
    "aqi_roll72",
    "aqi_std24",
    "hour_sin",
    "hour_cos",
    "weekday",
    "is_weekend",
    "month",
]
TARGET_TIME_FEATURES = ["t_hour_sin", "t_hour_cos", "t_weekday", "t_is_weekend", "t_month"]

FEATURE_LABELS = {
    "aqi": "当前 AQI",
    "step": "提前小时数",
    "pm2_5": "PM2.5 浓度",
    "pm10": "PM10 浓度",
    "o3": "O₃ 浓度",
    "no2": "NO₂ 浓度",
    "so2": "SO₂ 浓度",
    "co": "CO 浓度",
    "temperature": "气温",
    "humidity": "相对湿度",
    "pressure": "气压",
    "wind_speed": "风速",
    "wind_dir_sin": "风向(正弦)",
    "wind_dir_cos": "风向(余弦)",
    "precipitation": "降水量",
    "boundary_layer_height": "边界层高度",
    "aqi_lag1": "前 1 小时 AQI",
    "aqi_lag2": "前 2 小时 AQI",
    "aqi_lag3": "前 3 小时 AQI",
    "aqi_lag6": "前 6 小时 AQI",
    "aqi_lag12": "前 12 小时 AQI",
    "aqi_lag24": "前 24 小时 AQI",
    "aqi_lag48": "前 48 小时 AQI",
    "pm25_lag1": "前 1 小时 PM2.5",
    "pm25_lag6": "前 6 小时 PM2.5",
    "pm25_lag24": "前 24 小时 PM2.5",
    "aqi_roll6": "AQI 6h 均值",
    "aqi_roll24": "AQI 24h 均值",
    "aqi_roll72": "AQI 72h 均值",
    "aqi_std24": "AQI 24h 波动",
    "hour_sin": "时刻(正弦)",
    "hour_cos": "时刻(余弦)",
    "weekday": "星期",
    "is_weekend": "是否周末",
    "month": "月份",
    "t_hour_sin": "预测时刻(正弦)",
    "t_hour_cos": "预测时刻(余弦)",
    "t_weekday": "预测星期",
    "t_is_weekend": "预测是否周末",
    "t_month": "预测月份",
}


def build_dataset(city: City, days: int = 120) -> pd.DataFrame:
    air = air_frame(city, days * 24)
    weather = weather_frame(city, days * 24)
    if air.empty or weather.empty:
        raise ValueError(f"{city.name} 数据不足，无法训练模型")

    frame = (
        pd.merge(air, weather, on="timestamp", how="inner").sort_values("timestamp").reset_index(drop=True)
    )
    if len(frame) < 200:
        raise ValueError(f"{city.name} 有效样本仅 {len(frame)} 条，至少需要 200 条")

    frame = frame.set_index("timestamp").asfreq("h").reset_index()
    radians = np.deg2rad(frame["wind_direction"].astype(float).fillna(0))
    frame["wind_dir_sin"] = np.sin(radians)
    frame["wind_dir_cos"] = np.cos(radians)

    for lag in (1, 2, 3, 6, 12, 24, 48):
        frame[f"aqi_lag{lag}"] = frame["aqi"].shift(lag)
    for lag in (1, 6, 24):
        frame[f"pm25_lag{lag}"] = frame["pm2_5"].shift(lag)
    frame["aqi_roll6"] = frame["aqi"].shift(1).rolling(6).mean()
    frame["aqi_roll24"] = frame["aqi"].shift(1).rolling(24).mean()
    frame["aqi_roll72"] = frame["aqi"].shift(1).rolling(72).mean()
    frame["aqi_std24"] = frame["aqi"].shift(1).rolling(24).std()

    stamp = frame["timestamp"]
    frame["hour_sin"] = np.sin(2 * np.pi * stamp.dt.hour / 24)
    frame["hour_cos"] = np.cos(2 * np.pi * stamp.dt.hour / 24)
    frame["weekday"] = stamp.dt.dayofweek
    frame["is_weekend"] = (stamp.dt.dayofweek >= 5).astype(int)
    frame["month"] = stamp.dt.month
    usable = len(frame.dropna(subset=BASE_FEATURES))
    if usable < 120:
        raise ValueError(f"{city.name} 特征构造后样本不足（{usable} 条）")
    return frame


PERSIST = "持续性基线"
DAILY = "昨日同期"
CANDIDATES = {
    "随机森林": RandomForestRegressor(n_estimators=32, max_depth=9, random_state=42, n_jobs=1),
    "GBDT": GradientBoostingRegressor(n_estimators=40, max_depth=3, random_state=42),
    "直方图梯度提升": HistGradientBoostingRegressor(
        max_iter=55, max_leaf_nodes=15, random_state=42, early_stopping=False
    ),
}


def windows(frame, horizon):
    """按真实钟点找标签，每一组特征和目标都必须处于同一段连续序列。"""
    indexed = frame.set_index("timestamp")
    y = indexed.aqi.asfreq("h")
    target = pd.concat([y.shift(-h) for h in range(1, horizon + 1)], axis=1)
    prior = pd.concat([y.shift(24 - h) for h in range(1, horizon + 1)], axis=1)
    valid = target.notna().all(axis=1) & prior.notna().all(axis=1) & y.notna()
    source = indexed.source.reindex(y.index)
    # 排除从站点归档切换至接口估算的跨源标签窗口。
    for step in range(1, horizon + 1):
        valid &= source.eq(source.shift(-step))
    # 特征仅在起报时检查。未来某项气象或污染物缺测不应删除有效的 AQI 标签。
    valid &= indexed[BASE_FEATURES].notna().all(axis=1)
    idx = target.index[valid]
    return indexed.loc[idx], target.loc[idx].to_numpy(), prior.loc[idx].to_numpy()


def features(rows, h):
    x = np.repeat(rows[BASE_FEATURES].to_numpy(dtype=float), h, axis=0)
    steps = np.tile(np.arange(1, h + 1), len(rows))
    ts = rows.index.repeat(h) + pd.to_timedelta(steps, unit="h")
    angle = 2 * np.pi * ts.hour / 24
    return np.column_stack(
        [x, np.sin(angle), np.cos(angle), ts.dayofweek, ts.dayofweek >= 5, ts.month, steps]
    )


def score(y, pred):
    return {
        "mae": round(float(np.abs(y - pred).mean()), 2),
        "rmse": round(float(np.sqrt(np.mean((y - pred) ** 2))), 2),
        "r2": round(float(r2_score(y.ravel(), pred.ravel())), 4),
    }


def train(city, horizon=24):
    from sklearn.base import clone

    started = time.perf_counter()
    h = max(1, min(int(horizon), 24))
    rows, y, daily = windows(build_dataset(city), h)
    size = max(24, h + 12, len(rows) // 6)
    split, test = len(rows) - 2 * size, len(rows) - size
    # 训练标签最晚到验证开始前一小时，验证标签同样不能跨入测试期。
    if split - h < 48:
        raise ValueError("连续样本不足，无法安全划分训练、验证和测试集")
    valid = slice(split, test - h)
    baseline = np.repeat(rows.aqi.to_numpy()[:, None], h, axis=1)
    predictions = {PERSIST: baseline, DAILY: daily}
    x = features(rows, h)
    with threadpool_limits(limits=1):
        fitted = {}
        for name, prototype in CANDIDATES.items():
            model = clone(prototype)
            end = (split - h) * h
            model.fit(x[:end], y.ravel()[:end])
            predictions[name] = np.clip(model.predict(x).reshape(y.shape), 1, 500)
            fitted[name] = model
        ranking = sorted(predictions, key=lambda n: np.abs(predictions[n][valid] - y[valid]).mean())
        winner = ranking[0]
        results = [
            dict(
                name=n,
                validation=score(y[valid], predictions[n][valid])["mae"],
                **score(y[test:], predictions[n][test:]),
            )
            for n in ranking
        ]
        final = None
        if winner in fitted:
            final = fitted[winner].fit(x, y.ravel())
    # 统一用森林解释特征，避免把基线的结果误标成特征贡献。
    weights = fitted["随机森林"].feature_importances_
    importance = sorted(
        [
            {"name": FEATURE_LABELS.get(k, k), "value": round(float(v * 100), 2)}
            for k, v in zip(BASE_FEATURES + TARGET_TIME_FEATURES + ["step"], weights)
        ],
        key=lambda r: -r["value"],
    )[:10]
    pred = predictions[winner]
    spread = np.quantile(np.abs(y[valid] - pred[valid]), 0.9, axis=0)
    baseline_mae = score(y[test:], baseline[test:])["mae"]
    metrics = [
        dict(
            horizon=i + 1,
            baseline_mae=score(y[test:, i], baseline[test:, i])["mae"],
            **score(y[test:, i], pred[test:, i]),
        )
        for i in range(h)
    ]
    filename = f"v2_{city.pk}_{h}_{time.time_ns()}.joblib"
    store = Path(settings.MODEL_DIR)
    store.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        dict(
            model=final,
            scores=results,
            spread=spread,
            test=size,
            test_start=str(rows.index[test]),
            test_end=str(rows.index[-1]),
        ),
        store / filename,
        compress=3,
    )
    with transaction.atomic():
        ForecastModel.objects.filter(city=city, horizon=h).update(is_active=False)
        record = ForecastModel.objects.create(
            city=city,
            horizon=h,
            algorithm=winner,
            samples=len(rows),
            artifact=filename,
            feature_importance=importance,
            metrics=metrics,
            baseline_mae=baseline_mae,
            duration_ms=int((time.perf_counter() - started) * 1000),
            **score(y[test:], pred[test:]),
        )
    cache.clear()
    return record


def get_active_model(city, horizon=24):
    return ForecastModel.objects.filter(
        city=city, horizon=horizon, is_active=True, artifact__startswith="v2_"
    ).first()


def predict(city, horizon=24, auto_train=True):
    start = time.perf_counter()
    h = max(1, min(int(horizon), 24))
    origin = city_latest_time(city)
    if not origin:
        raise ValueError("请先同步数据")
    record = get_active_model(city, h)
    key = f"predict:{city.pk}:{h}:{origin.timestamp()}:{record.pk if record else 0}"
    cached = cache.get(key)
    if cached:
        return cached
    obj = None
    if record and Path(record.artifact).name == record.artifact:
        try:
            obj = joblib.load(Path(settings.MODEL_DIR) / record.artifact)
        except Exception:
            logger.warning("模型文件不可用，使用持续性基线")
    if not obj and not auto_train:
        raise ValueError(f"{city.name} 尚未训练 {h} 小时预测模型")
    frame = air_frame(city, 96).set_index("timestamp").asfreq("h")
    last = frame.index[-1]
    predictions = np.repeat(frame.aqi.iloc[-1], h)
    if obj and record.algorithm == DAILY:
        predictions = frame.aqi.iloc[-24:].to_numpy()[:h]
        if len(predictions) < h or not np.isfinite(predictions).all():
            predictions = np.repeat(frame.aqi.iloc[-1], h)
            obj = None
    elif obj and obj["model"] is not None:
        try:
            row = build_dataset(city).dropna(subset=BASE_FEATURES).set_index("timestamp").loc[[last]]
            with threadpool_limits(limits=1):
                predictions = obj["model"].predict(features(row, h))
        except (KeyError, ValueError):
            obj = None
    predicted = np.round(np.clip(predictions, 1, 500), 1).tolist()
    ts = [last + timedelta(hours=i) for i in range(1, h + 1)]
    times = [v.strftime("%m-%d %H:%M") for v in ts]
    model = dict(
        algorithm=PERSIST,
        samples=0,
        horizon=h,
        mae="—",
        rmse="—",
        r2="—",
        baseline_mae="—",
        improvement="—",
        trained_at="无可用模型或近期特征不全",
    )
    if obj:
        model.update(
            id=record.id,
            algorithm=record.algorithm,
            samples=record.samples,
            trained_at=timezone.localtime(record.trained_at).strftime("%Y-%m-%d %H:%M"),
            mae=record.mae,
            rmse=record.rmse,
            r2=record.r2,
            baseline_mae=record.baseline_mae,
            improvement=round((1 - record.mae / record.baseline_mae) * 100, 1)
            if record.baseline_mae
            else "—",
        )
    spread = obj["spread"] if obj else np.zeros(h)
    peak = max(predicted)
    actual = frame.tail(48)
    # 仅记录尚未发生的首发预测，重算不能改写历史。
    if h == 24 and obj and origin <= timezone.now() < origin + timedelta(hours=1):
        Prediction.objects.get_or_create(
            city=city, origin=origin, defaults={"values": predicted, "algorithm": model["algorithm"]}
        )
    result = {
        "city": {"id": city.id, "name": city.name, "code": city.code},
        "model": model,
        "origin": str(last),
        "stale": timezone.now() >= origin + timedelta(hours=2),
        "actual": {
            "times": actual.index.strftime("%m-%d %H:%M").tolist(),
            "aqi": [None if pd.isna(v) else int(v) for v in actual.aqi],
        },
        "forecast": {
            "times": times,
            "aqi": predicted,
            "low": np.maximum(1, predictions - spread).round(1).tolist(),
            "high": np.minimum(500, predictions + spread).round(1).tolist(),
            "levels": [aqi_level(v) for v in predicted],
            "peak": peak,
            "peak_level": aqi_level(peak),
            "avg": round(sum(predicted) / h, 1),
        },
        "scores": obj["scores"] if obj else [],
        "test_size": obj["test"] if obj else 0,
        "metrics": record.metrics if obj else [],
        "feature_importance": record.feature_importance if obj else [],
        "prediction_duration_ms": int((time.perf_counter() - start) * 1000),
        "training_duration_ms": record.duration_ms if obj else 0,
    }
    cache.set(key, result, 90)
    return result
