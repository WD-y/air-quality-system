from django.contrib import admin

from forecast.models import ForecastModel


@admin.register(ForecastModel)
class ForecastModelAdmin(admin.ModelAdmin):
    list_display = ("city", "algorithm", "horizon", "mae", "rmse", "r2", "samples", "trained_at", "is_active")
    list_filter = ("city", "algorithm", "is_active")
