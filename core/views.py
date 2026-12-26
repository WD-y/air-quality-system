from django.shortcuts import render


def dashboard(request):
    return render(request, "core/dashboard.html", {"active": "dashboard"})


def analysis(request):
    return render(request, "core/analysis.html", {"active": "analysis"})


def forecast_page(request):
    return render(request, "core/forecast.html", {"active": "forecast"})


def data_page(request):
    return render(request, "core/data.html", {"active": "data"})


def assistant_page(request):
    return render(request, "core/assistant.html", {"active": "assistant"})


def map_page(request, screen=False):
    return render(request, "core/map.html", {"active": "screen" if screen else "map", "screen": screen})
