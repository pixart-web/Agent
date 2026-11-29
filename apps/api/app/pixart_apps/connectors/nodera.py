"""Nodera connector (read-only), from Nodera's published OpenAPI ("Nodera Core API" 0.1.0,
`api/openapi/openapi.json`) and docs/API.md:

- `GET /health` (unauthenticated);
- `GET /api/v1/applications?limit&offset` with `Authorization: Bearer <API token>`; the token
  is bound to one organisation and carries the scope `applications.read`; `X-Nodera-Org`, when
  sent, must match the token's organisation.

Kiko only reads. It does not request deployment, node, domain, backup or agent scopes, so a
connection never gives Kiko infrastructure control.
"""

from app.pixart_apps.connectors.base import Capability, HealthResult
from app.pixart_apps.connectors.http import (
    ConnectorContractError,
    ConnectorHttpClient,
    ConnectorUnavailableError,
)

NODERA_SCOPES = frozenset({"applications.read"})
APPLICATION_STATUSES = {"unknown", "running", "stopped", "degraded", "failed", "deregistered"}
CATALOGUE = (
    Capability(
        key="nodera.applications.list",
        description="List the applications Nodera manages and their status",
        requires_scope="applications.read",
    ),
)


def nodera_capabilities(granted_scopes: list[str]) -> list[Capability]:
    return [item for item in CATALOGUE if item.requires_scope in granted_scopes]


class NoderaConnector:
    product_key = "nodera"
    contract = "nodera-core-api@0.1.0"

    def __init__(self, client: ConnectorHttpClient, organization_id: str | None = None) -> None:
        self.client = client
        if organization_id:
            self.client.headers["X-Nodera-Org"] = organization_id

    def health(self) -> HealthResult:
        try:
            response = self.client.request("GET", "/health")
        except ConnectorUnavailableError as error:
            return HealthResult(False, f"unreachable: {error}")
        return HealthResult(response.status_code == 200, f"HTTP {response.status_code}")

    def capabilities(self, granted_scopes: list[str]) -> list[Capability]:
        return nodera_capabilities(granted_scopes)

    def list_applications(self, limit: int = 50, offset: int = 0) -> list[dict]:
        response = self.client.request("GET", f"/api/v1/applications?limit={limit}&offset={offset}")
        if response.status_code != 200:
            raise ConnectorContractError(f"unexpected HTTP {response.status_code}")
        body = response.json()
        items = body.get("items") if isinstance(body, dict) else None
        if not isinstance(items, list):
            raise ConnectorContractError("ApplicationPage.items missing")
        result = []
        for item in items:
            if not isinstance(item, dict) or item.get("status") not in APPLICATION_STATUSES:
                raise ConnectorContractError("Application does not match the contract")
            result.append(
                {
                    "id": item["id"],
                    "name": item["name"],
                    "kind": item["kind"],
                    "environment": item["environment"],
                    "status": item["status"],
                }
            )
        return result
