from django import get_version

from datahub.models import City


def site_context(request):
    try:
        cities = list(City.objects.filter(is_active=True).values("name", "code", "province"))
    except Exception:
        cities = []
    groups: dict[str, list] = {}
    for city in cities:
        groups.setdefault(city["province"] or "其他", []).append(city)
    from assistant.llm import is_configured
    from core.models import Profile

    profile = Profile.objects.filter(user=request.user).first() if request.user.is_authenticated else None
    return {
        "qwen": is_configured(),
        "prefs": {
            "home": profile.home,
            "audience": profile.audience,
            "favorites": profile.favorites,
            "threshold": profile.threshold,
        }
        if profile
        else {},
        "site_name": "城市空气质量与气象数据分析及预测系统",
        "city_options": cities,
        "city_groups": [{"province": k, "cities": v} for k, v in groups.items()],
        "django_version": get_version(),
    }
