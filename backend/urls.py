from django.urls import path

from backend.health import health

urlpatterns = [
    path("api/health", health),
]
