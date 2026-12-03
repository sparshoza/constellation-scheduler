from django.urls import path

from backend.gql.context import graphql_view
from backend.gql.schema import schema
from backend.health import health
from backend.sandboxes.cron import daily

urlpatterns = [
    path("api/health", health),
    path("api/cron/daily", daily),
    path("graphql", graphql_view(schema)),
]
