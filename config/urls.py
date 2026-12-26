from django.contrib import admin
from django.urls import path

from core import views, views_api

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", views.dashboard, name="dashboard"),
    path("analysis/", views.analysis, name="analysis"),
    path("forecast/", views.forecast_page, name="forecast"),
    path("data/", views.data_page, name="data"),
    path("assistant/", views.assistant_page, name="assistant"),
    path("api/cities/", views_api.CitiesView.as_view(), name="api-cities"),
    path("api/cities/remove/", views_api.CityRemoveView.as_view(), name="api-cities-remove"),
    path("api/overview/", views_api.OverviewView.as_view(), name="api-overview"),
    path("api/compare/", views_api.CompareView.as_view(), name="api-compare"),
    path("api/analysis/<str:kind>/", views_api.AnalysisView.as_view(), name="api-analysis"),
    path("api/forecast/history/", views_api.ForecastHistoryView.as_view(), name="api-forecast-history"),
    path("api/forecast/", views_api.ForecastView.as_view(), name="api-forecast"),
    path("api/places/search/", views_api.PlaceSearchView.as_view(), name="api-places-search"),
    path("api/places/adopt/", views_api.PlaceAdoptView.as_view(), name="api-places-adopt"),
    path("api/sync/logs/", views_api.SyncLogsView.as_view(), name="api-sync-logs"),
    path("api/sync/", views_api.SyncView.as_view(), name="api-sync"),
    path("api/records/", views_api.RecordsView.as_view(), name="api-records"),
    path("api/assistant/", views_api.AssistantView.as_view(), name="api-assistant"),
]
