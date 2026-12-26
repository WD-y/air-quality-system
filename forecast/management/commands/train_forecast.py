"""示例：python manage.py train_forecast --hours 24 --workers 8"""

from concurrent.futures import ProcessPoolExecutor, as_completed

from django.core.management.base import BaseCommand

from forecast.trainer import init_worker, train_worker


class Command(BaseCommand):
    help = "为城市训练空气质量预测模型"

    def add_arguments(self, parser):
        parser.add_argument("--hours", type=int, default=24)
        parser.add_argument("--cities", type=str, default="", help="城市名称，逗号分隔，默认全部")
        parser.add_argument("--skip-trained", action="store_true", help="跳过已存在同步长模型的城市")
        parser.add_argument("--workers", type=int, default=8, help="并行进程数，1 表示单进程")

    def handle(self, *args, **options):
        from datahub.models import City
        from forecast.models import ForecastModel

        names = [item.strip() for item in options["cities"].split(",") if item.strip()]
        hours = options["hours"]
        cities = City.objects.filter(is_active=True)
        if names:
            cities = cities.filter(name__in=names)

        tasks = []
        for city in cities:
            if options["skip_trained"] and ForecastModel.objects.filter(
                city=city, horizon=hours, is_active=True, artifact__startswith="v2_"
            ).exists():
                self.stdout.write(f"{city.name}: 已存在模型，跳过")
                continue
            tasks.append((city.id, city.name, hours))

        workers = max(1, int(options["workers"] or 1))
        if workers == 1 or len(tasks) <= 1:
            for task in tasks:
                self._report(train_worker(task))
            return

        with ProcessPoolExecutor(max_workers=workers, initializer=init_worker) as pool:
            futures = [pool.submit(train_worker, task) for task in tasks]
            for future in as_completed(futures):
                self._report(future.result())

    def _report(self, item: dict) -> None:
        if item["ok"]:
            self.stdout.write(
                self.style.SUCCESS(
                    f"{item['city']}: MAE={item['mae']} RMSE={item['rmse']} R²={item['r2']} "
                    f"基线MAE={item['baseline_mae']} 样本={item['samples']}"
                )
            )
        else:
            self.stdout.write(self.style.ERROR(f"{item['city']}: 训练失败 {item['error']}"))
