from django.db import models

from datahub.models import City


class ForecastModel(models.Model):
    """一次模型训练产物，保留指标与特征重要性便于对比展示"""

    city = models.ForeignKey(City, on_delete=models.CASCADE, related_name="forecast_models")
    algorithm = models.CharField("算法", max_length=64, default="GradientBoosting")
    horizon = models.IntegerField("预测步长(小时)", default=24)
    trained_at = models.DateTimeField("训练时间", auto_now_add=True)
    samples = models.IntegerField("训练样本数", default=0)
    mae = models.FloatField("平均绝对误差", default=0)
    rmse = models.FloatField("均方根误差", default=0)
    r2 = models.FloatField("决定系数 R²", default=0)
    baseline_mae = models.FloatField("持续性基线 MAE", default=0)
    metrics = models.JSONField("分步长指标", default=list, blank=True)
    feature_importance = models.JSONField("特征重要性", default=list, blank=True)
    artifact = models.CharField("模型文件", max_length=255, blank=True)
    is_active = models.BooleanField("启用", default=True)
    duration_ms = models.IntegerField("训练耗时(ms)", default=0)

    class Meta:
        verbose_name = "预测模型"
        verbose_name_plural = verbose_name
        ordering = ["-trained_at"]

    def __str__(self):
        return f"{self.city.name} {self.algorithm} h={self.horizon} MAE={self.mae:.2f}"


class Prediction(models.Model):
    city = models.ForeignKey(City, on_delete=models.CASCADE)
    origin = models.DateTimeField()
    issued = models.DateTimeField(auto_now_add=True)
    values = models.JSONField()
    algorithm = models.CharField(max_length=64)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["city", "origin"], name="forecast_origin")]
