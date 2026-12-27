from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.core.cache import caches
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from datahub.models import AirQualityRecord, City

from .models import Profile

AUDIENCES = ["普通市民", "关注儿童", "关注老人", "敏感人群"]


def notify(profile, name):
    row = (
        AirQualityRecord.objects.filter(city__name=name, city__is_active=True)
        .exclude(source="legacy")
        .first()
    )
    if not row or row.aqi < profile.threshold or (timezone.now() - row.timestamp).total_seconds() > 7200:
        return
    stamp = timezone.localtime(row.timestamp).strftime("%Y-%m-%d %H:%M")
    note = f"{stamp} · {name} AQI {row.aqi}，达到你的提醒值 {profile.threshold}。请关注变化，合理安排户外活动。"
    if note not in profile.messages:
        profile.messages = [note, *profile.messages][:25]
        profile.save(update_fields=["messages"])


@sensitive_post_parameters("password", "password1", "password2")
@never_cache
@require_http_methods(["GET", "POST"])
def account(request):
    action = request.POST.get("action")
    if request.user.is_authenticated:
        if action == "logout":
            logout(request)
            return redirect("/")
        profile, _ = Profile.objects.get_or_create(user=request.user)
        if action == "save":
            names = set(City.objects.filter(is_active=True).values_list("name", flat=True))
            home = request.POST.get("home")
            group = request.POST.get("audience")
            fav = list(dict.fromkeys(request.POST.getlist("favorites")))
            try:
                threshold = int(request.POST.get("threshold", ""))
            except ValueError:
                threshold = 0
            if (
                home in names
                and group in AUDIENCES
                and 1 <= threshold <= 500
                and set(fav) <= names
                and len(fav) <= 12
            ):
                profile.home, profile.audience, profile.threshold, profile.favorites = (
                    home,
                    group,
                    threshold,
                    fav,
                )
                profile.save(update_fields=["home", "audience", "threshold", "favorites"])
                messages.success(request, "偏好已保存")
            else:
                messages.error(request, "请检查城市、阈值和收藏数量")
            return redirect("/account/")
        if action == "clear":
            profile.messages, profile.recent, profile.chats = [], [], []
            profile.save(update_fields=["messages", "recent", "chats"])
            return redirect("/account/")
        for name in set([profile.home, *profile.favorites]):
            notify(profile, name)
        return render(
            request, "core/account.html", dict(active="account", profile=profile, groups=AUDIENCES)
        )
    signup = action == "register" or (not action and request.GET.get("register") == "1")
    data = request.POST if request.method == "POST" else None
    if data is not None:
        key = f"auth:{request.META.get('REMOTE_ADDR')}"
        cache = caches["limits"]
        cache.add(key, 0, 300)
        if cache.incr(key) > 15:
            messages.error(request, "登录或注册失败次数过多，请在 5 分钟后重试。")
            # 模板渲染绑定的表单会触发验证，限流时不要再校验密码。
            data = None
    form = UserCreationForm(data) if signup else AuthenticationForm(request, data=data)
    if data is not None and form.is_valid():
        try:
            cache.decr(key)  # 成功请求不占用失败次数
        except ValueError:
            pass  # 校验期间计数已到期
        user = form.save() if signup else form.get_user()
        login(request, user)
        return redirect("/account/")
    return render(request, "core/account.html", dict(active="account", form=form, signup=signup))


class Preferences(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        profile, _ = Profile.objects.get_or_create(user=request.user)
        return Response({"chats": profile.chats})

    def post(self, request):
        profile, _ = Profile.objects.get_or_create(user=request.user)
        if "chats" in request.data:
            chats = request.data["chats"]
            if (
                not isinstance(chats, list)
                or len(chats) > 20
                or any(
                    not isinstance(c, dict)
                    or not isinstance(c.get("messages"), list)
                    or any(
                        not isinstance(m, dict) or not isinstance(m.get("text"), str) for m in c["messages"]
                    )
                    for c in chats
                )
            ):
                return Response({"detail": "会话数据无效"}, status=400)
            profile.chats = chats
            profile.save(update_fields=["chats"])
        else:
            name = request.data.get("city")
            if not isinstance(name, str) or not City.objects.filter(name=name, is_active=True).exists():
                return Response({"detail": "无效城市"}, status=400)
            profile.recent = [name] + [x for x in profile.recent if x != name][:11]
            profile.save(update_fields=["recent"])
            notify(profile, name)
        return Response({"saved": True})
