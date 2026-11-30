"""Outbound HTTP for Pixart product connectors: timeouts, bounded retries for safe methods,
idempotency keys for writes, request ids and a per-target circuit breaker. Every call goes to
an address that passed the registry's target check (HTTPS, no private hosts unless allowed)."""

import threading
import time
import uuid
from dataclasses import dataclass, field

import httpx

TIMEOUT_SECONDS = 5.0
SAFE_RETRIES = 2
BREAKER_FAILURES = 3
BREAKER_OPEN_SECONDS = 60.0


class ConnectorUnavailableError(Exception):
    """The product did not answer, answered with a server error, or the breaker is open."""


class ConnectorAuthError(Exception):
    """The product rejected Kiko's service credential (401/403)."""


class ConnectorContractError(Exception):
    """The product answered with something the contract does not allow."""


@dataclass
class _Breaker:
    failures: int = 0
    opened_at: float | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)


_BREAKERS: dict[str, _Breaker] = {}
_BREAKERS_LOCK = threading.Lock()


def _breaker(key: str) -> _Breaker:
    with _BREAKERS_LOCK:
        return _BREAKERS.setdefault(key, _Breaker())


def reset_breakers() -> None:
    with _BREAKERS_LOCK:
        _BREAKERS.clear()


class ConnectorHttpClient:
    def __init__(
        self,
        base_url: str,
        credential: str,
        *,
        extra_headers: dict[str, str] | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep=time.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {credential}", **(extra_headers or {})}
        self.transport = transport
        self.sleep = sleep
        self.breaker_key = self.base_url

    def request(
        self,
        method: str,
        path: str,
        *,
        json: dict | None = None,
        idempotency_key: str | None = None,
    ) -> httpx.Response:
        breaker = _breaker(self.breaker_key)
        with breaker.lock:
            if breaker.opened_at is not None:
                if time.monotonic() - breaker.opened_at < BREAKER_OPEN_SECONDS:
                    raise ConnectorUnavailableError("circuit open")
                breaker.opened_at = None  # half-open: let one call through
        safe = method.upper() in {"GET", "HEAD"}
        headers = {**self.headers, "X-Request-ID": str(uuid.uuid4())}
        if not safe:
            headers["Idempotency-Key"] = idempotency_key or str(uuid.uuid4())
        attempts = 1 + (SAFE_RETRIES if safe else 0)
        last_error: Exception | None = None
        with httpx.Client(
            timeout=TIMEOUT_SECONDS, follow_redirects=False, transport=self.transport
        ) as client:
            for attempt in range(attempts):
                try:
                    response = client.request(
                        method, self.base_url + path, headers=headers, json=json
                    )
                except httpx.HTTPError as error:
                    last_error = error
                else:
                    if response.status_code in (401, 403):
                        self._record(success=True)
                        raise ConnectorAuthError(f"credential rejected ({response.status_code})")
                    if response.status_code < 500:
                        self._record(success=True)
                        return response
                    last_error = ConnectorUnavailableError(f"server error {response.status_code}")
                if attempt + 1 < attempts:
                    self.sleep(0.2 * (2**attempt))
        self._record(success=False)
        raise ConnectorUnavailableError(str(last_error)) from last_error

    def _record(self, *, success: bool) -> None:
        breaker = _breaker(self.breaker_key)
        with breaker.lock:
            if success:
                breaker.failures = 0
                breaker.opened_at = None
            else:
                breaker.failures += 1
                if breaker.failures >= BREAKER_FAILURES:
                    breaker.opened_at = time.monotonic()
