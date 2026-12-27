"""给本地静态资源添加内容版本，避免页面改版后仍使用旧脚本。"""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@lru_cache(maxsize=128)
def _version(path, mtime_ns, size):
    return sha256(path.read_bytes()).hexdigest()[:16]


@register.simple_tag
def asset(name):
    url = static(name)
    source = finders.find(name)
    if not source:
        return url
    path = Path(source)
    info = path.stat()
    return f"{url}?v={_version(path, info.st_mtime_ns, info.st_size)}"
