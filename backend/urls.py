from django.urls import path

from backend.gql.context import graphql_view
from backend.gql.schema import schema
from backend.health import health

urlpatterns = [
    path("api/health", health),
    path("graphql", graphql_view(schema)),
]
