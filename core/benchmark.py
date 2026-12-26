"""运行 python manage.py shell -c "from core.benchmark import run; run()"。"""

from statistics import median
from time import perf_counter

from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext

from analytics.services import city_ranking, get_city, overview
from forecast.models import ForecastModel


def run():
    city = get_city("北京")
    for label, fn in [("全国排名", city_ranking), ("北京总览", lambda: overview(city, 168))]:
        cold, warm = [], []
        for _ in range(7):
            cache.clear()
            for group in (cold, warm):
                with CaptureQueriesContext(connection) as queries:
                    start = perf_counter()
                    data = fn()
                    group.append(((perf_counter() - start) * 1000, len(queries)))
                assert data
        for group in (cold, warm):
            print(
                label,
                "冷缓存" if group is cold else "热缓存",
                round(median(r[0] for r in group), 2),
                "ms",
                median(r[1] for r in group),
                "SQL",
            )
    rows = list(
        ForecastModel.objects.filter(
            is_active=True, city__is_active=True, horizon=24, artifact__startswith="v2_"
        )
    )
    if rows:
        print(
            "城市",
            len(rows),
            "胜平负",
            sum(r.mae < r.baseline_mae for r in rows),
            sum(r.mae == r.baseline_mae for r in rows),
            sum(r.mae > r.baseline_mae for r in rows),
        )
        print(
            "城市等权 MAE",
            round(sum(r.mae for r in rows) / len(rows), 3),
            "基线",
            round(sum(r.baseline_mae for r in rows) / len(rows), 3),
        )
