"""多进程训练支持：子进程先初始化 Django，再按城市训练模型。

放在独立模块中是为了让子进程能安全导入：本模块顶层不导入任何 Django 模型，
避免 spawn 模式下「Apps aren't loaded yet」。
"""

from __future__ import annotations

import os


def init_worker() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()


def train_worker(task: tuple[int, str, int]) -> dict:
    city_id, name, hours = task
    try:
        from datahub.models import City
        from forecast import engine

        record = engine.train(City.objects.get(pk=city_id), hours)
        return {
            "city": name,
            "ok": True,
            "mae": record.mae,
            "rmse": record.rmse,
            "r2": record.r2,
            "baseline_mae": record.baseline_mae,
            "samples": record.samples,
        }
    except Exception as exc:
        return {"city": name, "ok": False, "error": str(exc)}
    finally:
        try:
            from django.db import connection

            connection.close()
        except Exception:
            pass
