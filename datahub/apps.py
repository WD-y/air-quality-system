import os
import sys
import threading
import time

from django.apps import AppConfig


class DatahubConfig(AppConfig):
    name = "datahub"

    def ready(self):
        # 仅在 runserver 的单进程模式下启动自动同步，测试和迁移不触发
        running = "runserver" in sys.argv and (
            "--noreload" in sys.argv or os.environ.get("RUN_MAIN") == "true"
        )
        if running:
            self._start_auto_sync()

    def _start_auto_sync(self):
        from django.conf import settings

        minutes = int(getattr(settings, "AUTO_SYNC_MINUTES", 0) or 0)
        if minutes <= 0:
            return
        threading.Thread(target=self._auto_sync_loop, args=(minutes,), daemon=True).start()

    def _auto_sync_loop(self, minutes):
        import logging
        from datetime import timedelta

        from django.db.models import Max
        from django.utils import timezone

        from datahub.models import City, SyncLog
        from datahub.services.importer import import_all
        from datahub.services.public_data import import_day

        time.sleep(90)
        while True:
            try:
                day = timezone.localdate() - timedelta(days=1)
                if not SyncLog.objects.filter(
                    source="archive", status="success", message__startswith=str(day)
                ).exists():
                    try:
                        import_day(day)
                    except Exception as exc:
                        SyncLog.objects.create(source="archive", status="failed", message=str(exc)[:180])
                # 分批更新最久未同步的城市，避免开发服务器每次重启都重采全国。
                from django.db.models import Q

                hour = timezone.now().replace(minute=0, second=0, microsecond=0)
                cities = (
                    City.objects.filter(is_active=True)
                    .annotate(
                        latest=Max(
                            "weather_records__timestamp", filter=Q(weather_records__source="open-meteo")
                        )
                    )
                    .filter(Q(latest__isnull=True) | Q(latest__lt=hour))
                    .order_by("latest", "id")
                )
                names = list(cities.values_list("name", flat=True)[:100])
                if names:
                    import_all(days=2, workers=3, city_names=names)
            except Exception:
                logging.getLogger(__name__).exception("自动同步未完成")
            time.sleep(minutes * 60)
