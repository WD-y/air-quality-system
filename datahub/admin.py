from django.contrib import admin

from datahub.models import AirQualityRecord, City, SyncLog, WeatherRecord


@admin.register(City)
class CityAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "province", "latitude", "longitude", "baseline_aqi", "is_active")
    list_filter = ("is_active", "province")
    search_fields = ("name", "code")


@admin.register(AirQualityRecord)
class AirQualityRecordAdmin(admin.ModelAdmin):
    list_display = ("city", "timestamp", "aqi", "level", "pm2_5", "pm10", "o3", "no2")
    list_filter = ("city", "level")
    search_fields = ("city__name",)
    date_hierarchy = "timestamp"


@admin.register(WeatherRecord)
class WeatherRecordAdmin(admin.ModelAdmin):
    list_display = ("city", "timestamp", "temperature", "humidity", "wind_speed", "precipitation")
    list_filter = ("city",)
    date_hierarchy = "timestamp"


@admin.register(SyncLog)
class SyncLogAdmin(admin.ModelAdmin):
    list_display = ("city", "source", "status", "records", "duration_ms", "started_at")
    list_filter = ("status", "source", "city")
