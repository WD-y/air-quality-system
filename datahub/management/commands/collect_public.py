import time
from datetime import timedelta
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from datahub.bootstrap import ensure_cities
from datahub.models import SyncLog
from datahub.services.public_data import crawl, import_day


class Command(BaseCommand):
    help = "采集生态环境部公告和前 N 天全国监测归档"

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=1)

    def handle(self, *args, **options):
        ensure_cities()
        try:
            self.stdout.write(crawl().title)
        except Exception as exc:
            self.stderr.write(str(exc))
        total = 0
        for i in range(1, min(92, options["days"])+1):
            day = timezone.localdate() - timedelta(days=i)
            try:
                n = import_day(day)
                total += n
                self.stdout.write(f"{day} {n} 条")
            except Exception as exc:
                SyncLog.objects.create(source="archive", status="failed", message=f"{day} {str(exc)[:180]}")
                self.stderr.write(f"{day} {exc}")
            time.sleep(1)
        if options["days"] and not total:
            raise CommandError("未获取到历史数据")
