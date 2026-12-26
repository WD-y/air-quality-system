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
        from django.core.cache import cache

        from datahub.services.importer import import_all

        # 启动后先补一次，避免重启后长时间停留在旧数据上
        time.sleep(90)
        while True:
            try:
                # 增量同步不生成模拟数据：网络失败时保留已有真实数据，避免被覆盖
                from datahub.models import SyncLog
                from datahub.services.public_data import import_day
                from datetime import timedelta
                from django.utils import timezone

                day = timezone.localdate() - timedelta(days=1)
                if not SyncLog.objects.filter(source="archive", status="success", message__startswith=str(day)).exists():
                    try:
                        import_day(day)
                    except Exception as exc:
                        SyncLog.objects.create(source="archive", status="failed", message=str(exc)[:180])
                import_all(days=2, workers=2, city_names=["北京","上海","广州","深圳","成都","武汉","杭州","长沙","怀化","宜宾"])
                cache.clear()
            except Exception:
                import logging
                logging.getLogger(__name__).exception("自动同步未完成")
            time.sleep(minutes * 60)
