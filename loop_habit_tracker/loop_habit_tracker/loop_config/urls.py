from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include(("habits.api_urls", "api"), namespace="api")),
    path("", include("habits.urls")),
]
