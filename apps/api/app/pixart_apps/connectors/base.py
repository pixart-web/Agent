"""Connector contract. A connector exposes only what the product documents; it never invents
endpoints. `health()` and `capabilities()` are read-only."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Capability:
    key: str
    description: str
    requires_scope: str
    writes: bool = False
    requires_approval: bool = False


@dataclass(frozen=True)
class HealthResult:
    healthy: bool
    detail: str


class PixartConnector(Protocol):
    product_key: str
    contract: str

    def health(self) -> HealthResult: ...

    def capabilities(self, granted_scopes: list[str]) -> list[Capability]: ...
