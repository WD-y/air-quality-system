"""示例：python manage.py sync_data --days 60"""

from django.core.management.base import BaseCommand

from datahub.bootstrap import ensure_cities
from datahub.services.importer import import_all


class Command(BaseCommand):
    help = "采集城市空气质量与气象数据（在线抓取，失败时自动使用离线模拟数据）"

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=60, help="采集最近多少天的逐小时数据")
        parser.add_argument("--cities", type=str, default="", help="城市名称，逗号分隔，默认全部")
        parser.add_argument("--offline", action="store_true", help="强制使用离线模拟数据")
        parser.add_argument("--workers", type=int, default=6, help="并发抓取的线程数，1 表示串行")

    def handle(self, *args, **options):
        days = options["days"]
        names = [item.strip() for item in options["cities"].split(",") if item.strip()]
        created = ensure_cities()
        if created:
            self.stdout.write(self.style.SUCCESS(f"初始化城市 {created} 个"))
        self.stdout.write(f"开始同步最近 {days} 天数据 ...")
        results = import_all(
            days=days,
            city_names=names or None,
            allow_network=not options["offline"],
            workers=max(1, options["workers"]),
        )
        for item in results:
            if item.get("error"):
                self.stdout.write(self.style.ERROR(f"  {item['city']}: 失败 {item['error']}"))
            else:
                self.stdout.write(
                    self.style.SUCCESS(
                        f"  {item['city']}: {item['air_records']} 条空气 / {item['weather_records']} 条气象 "
                        f"| 来源 {item['source']} | 平均 AQI {item['avg_aqi']} | {item['duration_ms']}ms"
                    )
                )
        total = sum(item.get("records", 0) for item in results)
        self.stdout.write(self.style.SUCCESS(f"同步完成，共写入 {total} 条记录"))
