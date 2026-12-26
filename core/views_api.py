"""REST API 接口层。"""

from __future__ import annotations

from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from analytics.services import (
    city_payload,
    city_ranking,
    compare,
    correlation,
    data_quality,
    get_city,
    overview,
    pattern,
    scatter,
)
from assistant.engine import answer as assistant_answer
from datahub.models import AirQualityRecord, Bulletin, City, SyncLog, WeatherRecord
from datahub.services import geocode, jobs
from forecast import engine as forecast_engine
from forecast.models import ForecastModel


def _fmt_ms(ms: int) -> str:
    """把毫秒格式化为易读字符串：例如 '2.3s' / '12ms' / '1m 34s'"""
    if ms < 1000:
        return f"{ms}ms"
    seconds = ms / 1000
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes = int(seconds // 60)
    secs = int(seconds % 60)
    return f"{minutes}m {secs}s"


def _as_int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _local_time(value) -> str:
    return timezone.localtime(value).strftime("%Y-%m-%d %H:%M")


class BaseAPIView(APIView):
    def handle_exception(self, exc):
        if isinstance(exc, (ValueError, City.DoesNotExist)):
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return super().handle_exception(exc)


class CitiesView(BaseAPIView):
    def get(self, request):
        cities = [city_payload(city) for city in City.objects.filter(is_active=True)]
        return Response(
            {
                "cities": cities,
                "ranking": city_ranking(
                    offset=max(0, min(30, _as_int(request.query_params.get("offset"), 0)))
                ),
            }
        )


class OverviewView(BaseAPIView):
    def get(self, request):
        city = get_city(request.query_params.get("city"))
        hours = max(24, min(_as_int(request.query_params.get("hours"), 72), 168))
        return Response(overview(city, hours))


class CompareView(BaseAPIView):
    def get(self, request):
        names = [item.strip() for item in request.query_params.get("cities", "").split(",") if item.strip()]
        if not names:
            names = list(City.objects.filter(is_active=True).values_list("name", flat=True)[:4])
        hours = max(24, min(_as_int(request.query_params.get("hours"), 72), 2160))
        return Response(compare(names[:6], hours))


class AnalysisView(BaseAPIView):
    def get(self, request, kind):
        city = get_city(request.query_params.get("city"))
        days = max(1, min(_as_int(request.query_params.get("days"), 30), 90))
        if kind == "correlation":
            return Response(correlation(city, days))
        if kind == "pattern":
            return Response(pattern(city, days))
        if kind == "scatter":
            return Response(scatter(city, days))
        if kind == "quality":
            return Response(data_quality(city, days))
        return Response({"detail": "未知的分析类型"}, status=status.HTTP_404_NOT_FOUND)


class ForecastView(BaseAPIView):
    def get_permissions(self):
        return [IsAdminUser()] if self.request.method == "POST" else []

    def get(self, request):
        city = get_city(request.query_params.get("city"))
        horizon = max(1, min(_as_int(request.query_params.get("hours"), 24), 24))
        return Response(forecast_engine.predict(city, horizon))

    def post(self, request):
        city = get_city(request.data.get("city"))
        horizon = max(1, min(_as_int(request.data.get("hours"), 24), 24))
        record = forecast_engine.train(city, horizon)
        return Response(
            {
                "detail": f"{city.name} 模型训练完成",
                "model_id": record.id,
                "mae": record.mae,
                "rmse": record.rmse,
                "r2": record.r2,
                "samples": record.samples,
                "trained_at": _local_time(record.trained_at),
                "training_duration_ms": record.duration_ms,
                "training_duration": _fmt_ms(record.duration_ms),
            }
        )


class ForecastHistoryView(BaseAPIView):
    def get(self, request):
        city = get_city(request.query_params.get("city"))
        rows = list(
            ForecastModel.objects.filter(city=city, artifact__startswith="v2_")
            .order_by("-trained_at")[:12]
            .values(
                "id",
                "algorithm",
                "horizon",
                "trained_at",
                "mae",
                "rmse",
                "r2",
                "baseline_mae",
                "samples",
                "is_active",
                "duration_ms",
            )
        )
        for row in rows:
            row["trained_at"] = _local_time(row["trained_at"])
            row["duration"] = _fmt_ms(row.get("duration_ms") or 0)
        from datetime import timedelta

        from forecast.models import Prediction

        checks = []
        for run in Prediction.objects.filter(city=city).order_by("-origin")[:12]:
            actuals = AirQualityRecord.objects.filter(
                city=city,
                source="archive",
                timestamp__gt=run.origin,
                timestamp__lte=run.origin + timedelta(hours=24),
            ).values_list("timestamp", "aqi")
            errors = [
                abs(run.values[int((ts - run.origin).total_seconds() / 3600) - 1] - v) for ts, v in actuals
            ]
            if errors:
                checks.append(
                    dict(
                        time=_local_time(run.origin),
                        algorithm=run.algorithm,
                        count=len(errors),
                        mae=round(sum(errors) / len(errors), 2),
                    )
                )
        return Response({"models": rows, "checks": checks})


class CityRemoveView(BaseAPIView):
    permission_classes = [IsAdminUser]
    """撤销一个城市：软删除（标记 is_active=False），保留原始记录便于恢复。"""

    def post(self, request):
        name = (request.data.get("city") or request.data.get("name") or "").strip()
        if not name:
            return Response({"detail": "请指定要撤销的城市名"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            city = City.objects.get(name=name)
        except City.DoesNotExist:
            return Response({"detail": f"城市「{name}」不存在"}, status=status.HTTP_404_NOT_FOUND)
        city.is_active = False
        city.save(update_fields=["is_active"])
        # 同时停用该城市所有预测模型
        ForecastModel.objects.filter(city=city).update(is_active=False)
        # 清空缓存
        from django.core.cache import cache

        cache.clear()
        return Response(
            {
                "detail": f"已撤销城市「{name}」的采集与预测",
                "city": city_payload(city),
                "action": "removed",
            }
        )


class PlaceSearchView(BaseAPIView):
    permission_classes = [IsAdminUser]
    """按地名检索全国任意城市、区县、乡镇。"""

    def get(self, request):
        query = request.query_params.get("q", "")
        return Response({"places": geocode.search_places(query)})


class PlaceAdoptView(BaseAPIView):
    permission_classes = [IsAdminUser]
    """将一个地点接入监测库，并立即采集其小时级数据。"""

    def post(self, request):
        result = geocode.adopt_place(
            name=request.data.get("name", ""),
            latitude=request.data.get("latitude"),
            longitude=request.data.get("longitude"),
            province=request.data.get("province", ""),
        )
        from django.core.cache import cache

        cache.clear()
        city = result["city"]
        detail = result["result"] or {}
        return Response(
            {
                "city": city_payload(city),
                "created": result["created"],
                "records": detail.get("records", 0),
                "source": detail.get("source", ""),
                "avg_aqi": detail.get("avg_aqi"),
            }
        )


class SyncView(BaseAPIView):
    permission_classes = [IsAdminUser]

    def get(self, request):
        with jobs.lock:
            return Response({**jobs.state, "results": list(jobs.state["results"])})

    def post(self, request):
        days = max(1, min(_as_int(request.data.get("days"), 60), 92))
        names = request.data.get("cities") or []
        if isinstance(names, str):
            names = [item.strip() for item in names.split(",") if item.strip()]
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            raise ValueError("城市列表格式错误")
        jobs.queue("public" if request.data.get("kind") == "public" else "weather", days, names)
        return Response({"queued": True}, status=202)


class SyncLogsView(BaseAPIView):
    def get(self, request):
        logs = SyncLog.objects.select_related("city").order_by("-started_at")[:30]
        return Response(
            {
                "bulletin": Bulletin.objects.order_by("-published").values().first(),
                "archive": AirQualityRecord.objects.filter(source="archive").count(),
                "air": AirQualityRecord.objects.exclude(source="legacy").count(),
                "weather": WeatherRecord.objects.exclude(source="legacy").count(),
                "logs": [
                    {
                        "id": log.id,
                        "city": log.city.name if log.city else "全部城市",
                        "source": log.source,
                        "started_at": _local_time(log.started_at),
                        "duration_ms": log.duration_ms,
                        "records": log.records,
                        "status": log.status,
                        "status_text": log.get_status_display(),
                        "message": log.message
                        if request.user.is_staff or log.status == "success"
                        else "同步未完成，保留上次记录",
                        "stats": log.stats,
                    }
                    for log in logs
                ],
            }
        )


class RecordsView(BaseAPIView):
    def get(self, request):
        city = get_city(request.query_params.get("city"))
        page = max(1, _as_int(request.query_params.get("page"), 1))
        page_size = min(max(_as_int(request.query_params.get("page_size"), 15), 5), 100)
        level = request.query_params.get("level", "").strip()

        queryset = AirQualityRecord.objects.exclude(source="legacy").filter(city=city)
        if level:
            queryset = queryset.filter(level=level)
        keyword = request.query_params.get("keyword", "").strip()
        if keyword:
            queryset = queryset.filter(
                Q(level__icontains=keyword) | Q(primary_pollutant__icontains=keyword)
            )

        total = queryset.count()
        start = (page - 1) * page_size
        rows = list(
            queryset.order_by("-timestamp").values(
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
            )[start : start + page_size]
        )
        timestamps = [row["timestamp"] for row in rows]
        weather_map = {
            item["timestamp"]: item
            for item in WeatherRecord.objects.exclude(source="legacy")
            .filter(city=city, timestamp__in=timestamps)
            .values("timestamp", "temperature", "humidity", "wind_speed", "precipitation")
        }
        for index, row in enumerate(rows):
            row["timestamp"] = _local_time(row["timestamp"])
            weather = weather_map.get(timestamps[index], {})
            row["temperature"] = weather.get("temperature")
            row["humidity"] = weather.get("humidity")
            row["wind_speed"] = weather.get("wind_speed")
            row["precipitation"] = weather.get("precipitation")

        return Response({"total": total, "page": page, "page_size": page_size, "rows": rows})


class AssistantView(BaseAPIView):
    def post(self, request):
        question = request.data.get("question")
        if not isinstance(question, str):
            raise ValueError("问题应为文本")
        question = question.strip()
        city = request.data.get("city")
        history = request.data.get("history") or []
        if not question:
            return Response({"detail": "问题不能为空"}, status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(history, list):
            history = []
        if city is not None and not isinstance(city, str):
            raise ValueError("城市应为文本")
        if len(question) > 500:
            raise ValueError("问题请限制在 500 字以内")
        from assistant import llm
        from core.models import Profile

        history = [
            item for item in history[-8:] if isinstance(item, dict) and isinstance(item.get("text"), str)
        ]
        audience = "普通市民"
        if request.user.is_authenticated:
            audience = (
                Profile.objects.filter(user=request.user).values_list("audience", flat=True).first()
                or audience
            )
        stream = request.data.get("stream") is True
        if llm.is_configured():
            from django.core.cache import caches

            cache = caches["limits"]
            cache.add("llm:minute", 0, 60)
            if cache.incr("llm:minute") > 6:
                return Response({"detail": "本分钟额度已用完，请稍后再试"}, status=429)
        payload = assistant_answer(question, city, history, audience=audience, stream=stream)
        if stream and "prompt" in payload:
            from django.http import StreamingHttpResponse

            return StreamingHttpResponse(llm.events(payload), content_type="application/x-ndjson")
        return Response(payload)
