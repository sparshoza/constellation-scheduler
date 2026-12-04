"""Per-request context: the visitor's sandbox, found once and announced in response headers."""

from __future__ import annotations

from datetime import datetime
from functools import cached_property

from django.http import HttpRequest
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from graphql import GraphQLError
from strawberry.django.views import GraphQLView, TemporalHttpResponse

from backend.fleet.models import OrbitSnapshot
from backend.sandboxes import services
from backend.sandboxes.models import Sandbox

SANDBOX_HEADER = "X-Sandbox-Id"
CREATED_HEADER = "X-Sandbox-Created"
NO_SANDBOX = (
    "This request names no sandbox. Ask for the sandbox field to start a session, then send its "
    "id in the X-Sandbox-Id header."
)


def utcnow() -> datetime:
    """The request clock. Tests patch this to fix the time."""
    return timezone.now()


class Context:
    """One per request. `now` is read once so every resolver sees the same time."""

    def __init__(self, request: HttpRequest, response: TemporalHttpResponse):
        self.request = request
        self.response = response
        self.now = utcnow()
        # Set per operation by schema.SessionGate.
        self.may_start_session = False

    @cached_property
    def _found(self) -> tuple[Sandbox, bool]:
        """The sandbox the request names (a fresh one if it is unknown or expired). A request
        that names none gets one only from an operation that starts a session."""
        sent = self.request.headers.get(SANDBOX_HEADER)
        if not sent and not self.may_start_session:
            raise GraphQLError(NO_SANDBOX, extensions={"code": "NO_SANDBOX"})
        sandbox, created = services.get_or_create_sandbox(sent, self.now)
        self.response[SANDBOX_HEADER] = str(sandbox.id)
        if created:
            self.response[CREATED_HEADER] = "1"
        return sandbox, created

    @property
    def sandbox(self) -> Sandbox:
        """The request's sandbox, looked up (or created) on first use."""
        return self._found[0]

    @property
    def created(self) -> bool:
        return self._found[1]

    @cached_property
    def snapshot(self) -> OrbitSnapshot:
        """The orbit snapshot of the sandbox's preset, which is what its plans use."""
        return OrbitSnapshot.objects.defer("csv_text").get(pk=self.sandbox.preset.snapshot_id)


class SandboxGraphQLView(GraphQLView):
    def get_context(self, request: HttpRequest, response: TemporalHttpResponse) -> Context:
        return Context(request, response)


def graphql_view(schema) -> object:
    return csrf_exempt(
        SandboxGraphQLView.as_view(schema=schema, graphql_ide=None, allow_queries_via_get=False)
    )
