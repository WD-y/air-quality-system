from django.conf import settings
from django.db import models


class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    home = models.CharField(max_length=32, default="北京")
    favorites = models.JSONField(default=list)
    audience = models.CharField(max_length=16, default="普通市民")
    threshold = models.PositiveSmallIntegerField(default=100)
    recent = models.JSONField(default=list)
    messages = models.JSONField(default=list)
    chats = models.JSONField(default=list)
