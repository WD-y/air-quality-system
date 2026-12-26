from django.db import models


class City(models.Model):
    """监测城市，保存经纬度用于调用公开气象/空气质量数据接口"""

    name = models.CharField("城市", max_length=32, unique=True)
    code = models.CharField("城市代码", max_length=16, unique=True)
    province = models.CharField("省份", max_length=32, blank=True)
    latitude = models.FloatField("纬度")
    longitude = models.FloatField("经度")
    baseline_aqi = models.FloatField("基准 AQI", default=80.0, help_text="离线模拟数据时使用的污染基准")
    is_active = models.BooleanField("启用", default=True)

    class Meta:
        verbose_name = "城市"
        verbose_name_plural = verbose_name
        ordering = ["id"]

    def __str__(self):
        return self.name


class AirQualityRecord(models.Model):
    """逐小时空气质量监测记录（Open-Meteo 模型估算或监测归档）"""

    city = models.ForeignKey(City, on_delete=models.CASCADE, related_name="air_records")
    source = models.CharField("来源", max_length=20, default="legacy")
    timestamp = models.DateTimeField("时间", db_index=True)
    pm2_5 = models.FloatField("PM2.5", null=True)
    pm10 = models.FloatField("PM10", null=True)
    o3 = models.FloatField("O₃", null=True)
    no2 = models.FloatField("NO₂", null=True)
    so2 = models.FloatField("SO₂", null=True)
    co = models.FloatField("CO", null=True, help_text="单位 mg/m³")
    aqi = models.IntegerField("AQI", default=0)
    primary_pollutant = models.CharField("首要污染物", max_length=32, blank=True)
    level = models.CharField("污染等级", max_length=8, blank=True)

    class Meta:
        verbose_name = "空气质量记录"
        verbose_name_plural = verbose_name
        ordering = ["-timestamp"]
        constraints = [
            models.UniqueConstraint(fields=["city", "timestamp"], name="uniq_air_city_ts"),
        ]

    def __str__(self):
        return f"{self.city.name} {self.timestamp:%Y-%m-%d %H:%M} AQI={self.aqi}"


class WeatherRecord(models.Model):
    """逐小时气象记录"""

    city = models.ForeignKey(City, on_delete=models.CASCADE, related_name="weather_records")
    source = models.CharField("来源", max_length=20, default="legacy")
    timestamp = models.DateTimeField("时间", db_index=True)
    temperature = models.FloatField("气温(℃)", null=True)
    humidity = models.FloatField("相对湿度(%)", null=True)
    pressure = models.FloatField("气压(hPa)", null=True)
    wind_speed = models.FloatField("风速(m/s)", null=True)
    wind_direction = models.FloatField("风向(°)", null=True)
    precipitation = models.FloatField("降水量(mm)", null=True)
    weather_code = models.IntegerField("天气代码", null=True)
    boundary_layer_height = models.FloatField("边界层高度(m)", null=True)

    class Meta:
        verbose_name = "气象记录"
        verbose_name_plural = verbose_name
        ordering = ["-timestamp"]
        constraints = [
            models.UniqueConstraint(fields=["city", "timestamp"], name="uniq_weather_city_ts"),
        ]

    def __str__(self):
        return f"{self.city.name} {self.timestamp:%Y-%m-%d %H:%M}"


class SyncLog(models.Model):
    """数据采集与清洗日志"""

    STATUS_CHOICES = [
        ("success", "成功"),
        ("partial", "部分成功"),
        ("failed", "失败"),
    ]

    city = models.ForeignKey(City, on_delete=models.SET_NULL, null=True, blank=True, related_name="sync_logs")
    source = models.CharField("数据来源", max_length=32, default="open-meteo")
    started_at = models.DateTimeField("开始时间", auto_now_add=True)
    finished_at = models.DateTimeField("结束时间", null=True, blank=True)
    duration_ms = models.IntegerField("耗时(ms)", default=0)
    records = models.IntegerField("写入记录数", default=0)
    status = models.CharField("状态", max_length=16, choices=STATUS_CHOICES, default="success")
    message = models.TextField("说明", blank=True)
    stats = models.JSONField("清洗统计", default=dict, blank=True)

    class Meta:
        verbose_name = "同步日志"
        verbose_name_plural = verbose_name
        ordering = ["-started_at"]

    def __str__(self):
        return f"{self.city.name if self.city else '批量'} {self.status} {self.started_at:%m-%d %H:%M}"


class Bulletin(models.Model):
    url = models.URLField(unique=True)
    title = models.CharField(max_length=200)
    published = models.DateField()
    pm25 = models.FloatField()
    pm10 = models.FloatField()
    fetched = models.DateTimeField(auto_now=True)
