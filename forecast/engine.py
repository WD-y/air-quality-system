"""空气质量预测引擎。

思路：以「当前时刻的污染物、气象与滞后特征」直接回归「未来第 h 小时 AQI」，
对 1~24 小时分别训练一个梯度提升回归器（直接多步预测），避免递归误差累积。
同时计算持续性基线（用当前 AQI 作为预测值）作为对照。
"""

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
from django.utils import timezone
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

from analytics.aqi import aqi_level
from analytics.services import air_frame, weather_frame
from datahub.models import City
from forecast.models import ForecastModel

logger = logging.getLogger(__name__)

BASE_FEATURES = [
    "pm2_5", "pm10", "o3", "no2", "so2", "co",
    "temperature", "humidity", "pressure", "wind_speed", "wind_dir_sin", "wind_dir_cos", "precipitation",
    "boundary_layer_height",
    "aqi_lag1", "aqi_lag2", "aqi_lag3", "aqi_lag6", "aqi_lag12", "aqi_lag24", "aqi_lag48",
    "pm25_lag1", "pm25_lag6", "pm25_lag24",
    "aqi_roll6", "aqi_roll24", "aqi_roll72", "aqi_std24",
    "hour_sin", "hour_cos", "weekday", "is_weekend", "month",
]
TARGET_TIME_FEATURES = ["t_hour_sin", "t_hour_cos", "t_weekday", "t_is_weekend", "t_month"]
FEATURES = BASE_FEATURES + TARGET_TIME_FEATURES

FEATURE_LABELS = {
    "pm2_5": "PM2.5 浓度", "pm10": "PM10 浓度", "o3": "O₃ 浓度", "no2": "NO₂ 浓度",
    "so2": "SO₂ 浓度", "co": "CO 浓度", "temperature": "气温", "humidity": "相对湿度",
    "pressure": "气压", "wind_speed": "风速", "wind_dir_sin": "风向(正弦)", "wind_dir_cos": "风向(余弦)",
    "precipitation": "降水量", "boundary_layer_height": "边界层高度", "aqi_lag1": "前 1 小时 AQI", "aqi_lag2": "前 2 小时 AQI",
    "aqi_lag3": "前 3 小时 AQI", "aqi_lag6": "前 6 小时 AQI", "aqi_lag12": "前 12 小时 AQI",
    "aqi_lag24": "前 24 小时 AQI", "aqi_lag48": "前 48 小时 AQI", "pm25_lag1": "前 1 小时 PM2.5",
    "pm25_lag6": "前 6 小时 PM2.5", "pm25_lag24": "前 24 小时 PM2.5", "aqi_roll6": "AQI 6h 均值",
    "aqi_roll24": "AQI 24h 均值", "aqi_roll72": "AQI 72h 均值", "aqi_std24": "AQI 24h 波动",
    "hour_sin": "时刻(正弦)", "hour_cos": "时刻(余弦)", "weekday": "星期", "is_weekend": "是否周末",
    "month": "月份", "t_hour_sin": "预测时刻(正弦)", "t_hour_cos": "预测时刻(余弦)",
    "t_weekday": "预测星期", "t_is_weekend": "预测是否周末", "t_month": "预测月份",
}


def build_dataset(city: City, days: int = 120) -> pd.DataFrame:
    air = air_frame(city, days * 24)
    weather = weather_frame(city, days * 24)
    if air.empty or weather.empty:
        raise ValueError(f"{city.name} 数据不足，无法训练模型")

    frame = pd.merge(air, weather, on="timestamp", how="inner").sort_values("timestamp").reset_index(drop=True)
    if len(frame) < 200:
        raise ValueError(f"{city.name} 有效样本仅 {len(frame)} 条，至少需要 200 条")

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
    frame = frame.dropna(subset=BASE_FEATURES + ["aqi"]).reset_index(drop=True)
    if len(frame) < 120:
        raise ValueError(f"{city.name} 特征构造后样本不足（{len(frame)} 条）")
    return frame


def _target_time_features(timestamps: pd.Series) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "t_hour_sin": np.sin(2 * np.pi * timestamps.dt.hour / 24),
            "t_hour_cos": np.cos(2 * np.pi * timestamps.dt.hour / 24),
            "t_weekday": timestamps.dt.dayofweek,
            "t_is_weekend": (timestamps.dt.dayofweek >= 5).astype(int),
            "t_month": timestamps.dt.month,
        },
        index=timestamps.index,
    )


def train(city: City, horizon: int = 24) -> ForecastModel:
    """训练并保存模型，返回模型记录。"""
    horizon = max(1, min(int(horizon), 48))
    _t0 = time.time()
    frame = build_dataset(city)
    models = []
    metrics = []
    residual_std = []
    all_true: list[float] = []
    all_pred: list[float] = []
    all_baseline: list[float] = []
    test_size = max(24, int(len(frame) * 0.18))

    for step in range(1, horizon + 1):
        target = frame["aqi"].shift(-step)
        features = pd.concat(
            [frame[BASE_FEATURES], _target_time_features(frame["timestamp"] + pd.Timedelta(hours=step))], axis=1
        )
        mask = target.notna() & features.notna().all(axis=1)
        x_data = features[mask]
        y_data = target[mask]
        split = max(48, len(x_data) - test_size)
        if len(x_data) <= split:
            raise ValueError("样本量不足，无法划分训练/测试集")

        model = GradientBoostingRegressor(
            n_estimators=80, learning_rate=0.08, max_depth=3, subsample=0.85, random_state=42
        )
        model.fit(x_data.iloc[:split], np.log1p(y_data.iloc[:split]))
        prediction = np.clip(np.expm1(model.predict(x_data.iloc[split:])), 0, 500)
        truth = y_data.iloc[split:].to_numpy()
        baseline = frame.loc[x_data.index[split:], "aqi"].to_numpy()

        all_true.extend(truth.tolist())
        all_pred.extend(prediction.tolist())
        all_baseline.extend(baseline.tolist())
        error = truth - prediction
        residual_std.append(float(np.std(error)))
        metrics.append(
            {
                "horizon": step,
                "mae": round(float(mean_absolute_error(truth, prediction)), 2),
                "rmse": round(float(mean_squared_error(truth, prediction) ** 0.5), 2),
                "r2": round(float(r2_score(truth, prediction)), 3) if len(truth) > 2 else 0,
                "baseline_mae": round(float(mean_absolute_error(truth, baseline)), 2),
            }
        )

        # 评估完成后用全量样本重训，用于真实预测
        final_model = GradientBoostingRegressor(
            n_estimators=80, learning_rate=0.08, max_depth=3, subsample=0.85, random_state=42
        )
        final_model.fit(x_data, np.log1p(y_data))
        models.append(final_model)

    importance = sorted(
        (
            {"name": FEATURE_LABELS.get(name, name), "value": round(float(score) * 100, 2)}
            for name, score in zip(FEATURES, models[0].feature_importances_)
        ),
        key=lambda item: item["value"],
        reverse=True,
    )[:10]

    last_timestamp = frame["timestamp"].iloc[-1]
    artifact_dir = Path(settings.MODEL_DIR)
    artifact_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{city.code}_h{horizon}_{timezone.now():%Y%m%d%H%M%S}.joblib"
    artifact_path = artifact_dir / filename
    joblib.dump(
        {
            "features": FEATURES,
            "models": models,
            "residual_std": residual_std,
            "metrics": metrics,
            "horizon": horizon,
            "last_timestamp": last_timestamp,
            "city_code": city.code,
        },
        artifact_path,
    )

    overall_mae = float(mean_absolute_error(all_true, all_pred))
    overall_rmse = float(mean_squared_error(all_true, all_pred) ** 0.5)
    overall_r2 = float(r2_score(all_true, all_pred))
    baseline_mae = float(mean_absolute_error(all_true, all_baseline))

    ForecastModel.objects.filter(city=city, horizon=horizon).update(is_active=False)
    record = ForecastModel.objects.create(
        city=city,
        algorithm="梯度提升树 GBDT",
        horizon=horizon,
        samples=int(len(frame)),
        mae=round(overall_mae, 2),
        rmse=round(overall_rmse, 2),
        r2=round(overall_r2, 4),
        baseline_mae=round(baseline_mae, 2),
        metrics=metrics,
        feature_importance=importance,
        artifact=str(artifact_path),
        duration_ms=int((time.time() - _t0) * 1000),
    )
    cache.delete(f"forecast:{city.code}:{horizon}")
    logger.info("城市 %s 模型训练完成 MAE=%.2f R2=%.3f", city.name, overall_mae, overall_r2)
    return record


def get_active_model(city: City, horizon: int = 24) -> ForecastModel | None:
    return ForecastModel.objects.filter(city=city, horizon=horizon, is_active=True).order_by("-trained_at").first()


def predict(city: City, horizon: int = 24, auto_train: bool = True) -> dict:
    horizon = max(1, min(int(horizon), 48))
    _p0 = time.time()
    cache_key = f"forecast:{city.code}:{horizon}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    record = get_active_model(city, horizon)
    artifact = None
    if record is not None:
        try:
            artifact = joblib.load(record.artifact)
        except Exception:
            # 模型文件丢失或损坏（如迁移目录后绝对路径失效），自动重训练
            logger.warning("模型文件不可用 %s，自动重新训练", record.artifact)
            artifact = None

    if artifact is None:
        if not auto_train:
            raise ValueError(f"{city.name} 尚未训练 {horizon} 小时预测模型")
        record = train(city, horizon)
        artifact = joblib.load(record.artifact)

    if artifact["horizon"] < horizon:
        raise ValueError("模型步长与请求不一致，请重新训练")

    frame = build_dataset(city)
    last = frame.iloc[-1]
    last_time = pd.Timestamp(last["timestamp"])
    steps = min(horizon, artifact["horizon"])

    predicted, low, high, times = [], [], [], []
    base_row = {name: float(last[name]) for name in BASE_FEATURES}
    for step in range(1, steps + 1):
        target_time = last_time + pd.Timedelta(hours=step)
        row = dict(base_row)
        row["t_hour_sin"] = float(np.sin(2 * np.pi * target_time.hour / 24))
        row["t_hour_cos"] = float(np.cos(2 * np.pi * target_time.hour / 24))
        row["t_weekday"] = target_time.dayofweek
        row["t_is_weekend"] = int(target_time.dayofweek >= 5)
        row["t_month"] = target_time.month
        features = pd.DataFrame([row])[artifact["features"]]
        value = float(np.expm1(artifact["models"][step - 1].predict(features)[0]))
        value = max(0.0, min(500.0, value))
        spread = 1.96 * artifact["residual_std"][step - 1]
        predicted.append(round(value, 1))
        low.append(round(max(0.0, value - spread), 1))
        high.append(round(min(500.0, value + spread), 1))
        times.append(target_time.strftime("%m-%d %H:%M"))

    actual_frame = frame.tail(48)
    peak = max(predicted) if predicted else 0
    result = {
        "city": {"id": city.id, "name": city.name, "code": city.code},
        "model": {
            "id": record.id,
            "algorithm": record.algorithm,
            "trained_at": timezone.localtime(record.trained_at).strftime("%Y-%m-%d %H:%M"),
            "samples": record.samples,
            "mae": record.mae,
            "rmse": record.rmse,
            "r2": record.r2,
            "baseline_mae": record.baseline_mae,
            "improvement": round((1 - record.mae / record.baseline_mae) * 100, 1) if record.baseline_mae else 0,
            "horizon": record.horizon,
        },
        "actual": {
            "times": [pd.Timestamp(value).strftime("%m-%d %H:%M") for value in actual_frame["timestamp"]],
            "aqi": [int(value) for value in actual_frame["aqi"]],
        },
        "forecast": {
            "times": times,
            "aqi": predicted,
            "low": low,
            "high": high,
            "levels": [
                {"aqi": value, "level": aqi_level(value)["level"], "color": aqi_level(value)["color"]} for value in predicted
            ],
            "peak": round(peak, 1),
            "peak_level": aqi_level(peak),
            "avg": round(sum(predicted) / len(predicted), 1) if predicted else 0,
        },
        "metrics": record.metrics,
        "feature_importance": record.feature_importance,
        "prediction_duration_ms": int((time.time() - _p0) * 1000),
        "training_duration_ms": record.duration_ms,
    }
    cache.set(cache_key, result, 300)
    return result


def history(city: City) -> list[dict]:
    since = timezone.now() - timedelta(days=30)
    return list(
        ForecastModel.objects.filter(city=city, trained_at__gte=since).values(
            "id", "algorithm", "horizon", "trained_at", "mae", "rmse", "r2", "baseline_mae", "samples", "is_active"
        )
    )
