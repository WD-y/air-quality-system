"""开发服务器内的单个后台采集任务。"""

from datetime import timedelta
from threading import Lock, Thread

from django.db import connections
from django.utils import timezone

from datahub.models import City, SyncLog
from datahub.services.importer import import_all
from datahub.services.public_data import crawl, import_day

lock = Lock()
state = {"running": False, "progress": 0, "total": 0, "results": [], "error": ""}


def queue(kind, days, names):
    with lock:
        if state["running"]:
            raise ValueError("已有任务正在采集")
        cities = City.objects.filter(is_active=True)
        if names:
            cities = cities.filter(name__in=names)
        total = cities.count() if kind == "weather" else 2
        if not total:
            raise ValueError("没有匹配的城市")
        state.update(running=True, progress=0, total=total, results=[], error="")
    Thread(target=run, args=(kind, days, names), daemon=True).start()


def report(row):
    with lock:
        state["progress"] += 1
        state["results"].append(row)


def run(kind, days, names):
    try:
        if kind == "weather":
            import_all(days=days, city_names=names, workers=3, progress=report)
        else:
            bulletin = crawl()
            report({"city": "生态环境部", "source": bulletin.title, "records": 1})
            n = import_day(timezone.localdate() - timedelta(days=1))
            report({"city": "全国", "source": "监测归档", "records": n})
    except Exception as exc:
        state["error"] = str(exc)[:180]
        SyncLog.objects.create(source=kind, status="failed", message=state["error"])
    finally:
        connections.close_all()
        state["running"] = False
