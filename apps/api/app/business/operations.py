"""Operations agent: watch sites, servers, certificates, domains and backups. Read-only: it
measures and opens incidents; fixing anything on a server is a red action planned for a person
to approve."""

import ipaddress
import socket
import ssl
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.autonomy.common import (
    Actor,
    AutopilotConflict,
    AutopilotNotFound,
    notify,
    require_manager,
    workspace_owner,
)
from app.core.time import utc_now
from app.models.business import OpsCheck, OpsIncident, OpsMonitor

SLOW_MS = 3_000
CertificateReader = Callable[[str, int], datetime]


def read_certificate_expiry(host: str, port: int = 443) -> datetime:
    context = ssl.create_default_context()
    with (
        socket.create_connection((host, port), timeout=10) as raw,
        context.wrap_socket(raw, server_hostname=host) as wrapped,
    ):
        certificate = wrapped.getpeercert()
    return datetime.fromtimestamp(ssl.cert_time_to_seconds(certificate["notAfter"]), UTC)


def validate_target(kind: str, target: str) -> str:
    target = target.strip()
    if kind in ("http", "nodera"):
        parsed = urlparse(target)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise AutopilotConflict("Use a full http(s) address")
        _reject_metadata_host(parsed.hostname)
    elif kind == "ssl":
        host = target.removeprefix("https://").split("/")[0]
        if not host or " " in host:
            raise AutopilotConflict("Use a host name, for example pixart.pt")
        _reject_metadata_host(host.split(":")[0])
        return host
    elif kind == "backup":
        if not target.startswith("/"):
            raise AutopilotConflict("Use an absolute folder path")
    elif kind == "domain" and ("/" in target or " " in target):
        raise AutopilotConflict("Use a domain name, for example pixart.pt")
    return target


def _reject_metadata_host(host: str) -> None:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return
    if address.is_link_local or address.is_multicast or address.is_unspecified:
        raise AutopilotConflict("This address cannot be monitored")


class OperationsService:
    def __init__(
        self,
        session: Session,
        transport: httpx.BaseTransport | None = None,
        certificate_reader: CertificateReader = read_certificate_expiry,
    ) -> None:
        self.session = session
        self.transport = transport
        self.certificate_reader = certificate_reader

    def list_monitors(self, actor: Actor) -> list[OpsMonitor]:
        return list(
            self.session.scalars(
                select(OpsMonitor)
                .where(OpsMonitor.workspace_id == actor.workspace_id)
                .order_by(OpsMonitor.name)
            )
        )

    def monitor(self, actor: Actor, monitor_id: UUID) -> OpsMonitor:
        item = self.session.scalar(
            select(OpsMonitor).where(
                OpsMonitor.id == monitor_id, OpsMonitor.workspace_id == actor.workspace_id
            )
        )
        if item is None:
            raise AutopilotNotFound("Monitor was not found")
        return item

    def create_monitor(self, actor: Actor, values: dict[str, object]) -> OpsMonitor:
        require_manager(actor)
        values["target"] = validate_target(str(values["kind"]), str(values["target"]))
        item = OpsMonitor(workspace_id=actor.workspace_id, next_check_at=utc_now(), **values)
        self.session.add(item)
        self.session.commit()
        return item

    def update_monitor(
        self, actor: Actor, monitor_id: UUID, values: dict[str, object]
    ) -> OpsMonitor:
        require_manager(actor)
        item = self.monitor(actor, monitor_id)
        if "target" in values:
            values["target"] = validate_target(item.kind, str(values["target"]))
        for key, value in values.items():
            setattr(item, key, value)
        self.session.commit()
        return item

    def delete_monitor(self, actor: Actor, monitor_id: UUID) -> None:
        require_manager(actor)
        self.session.delete(self.monitor(actor, monitor_id))
        self.session.commit()

    def checks(self, actor: Actor, monitor_id: UUID) -> list[OpsCheck]:
        self.monitor(actor, monitor_id)
        return list(
            self.session.scalars(
                select(OpsCheck)
                .where(OpsCheck.monitor_id == monitor_id)
                .order_by(OpsCheck.checked_at.desc())
                .limit(50)
            )
        )

    def incidents(self, actor: Actor, include_resolved: bool = False) -> list[OpsIncident]:
        query = select(OpsIncident).where(OpsIncident.workspace_id == actor.workspace_id)
        if not include_resolved:
            query = query.where(OpsIncident.status == "open")
        return list(self.session.scalars(query.order_by(OpsIncident.opened_at.desc()).limit(100)))

    def check_now(self, actor: Actor, monitor_id: UUID) -> OpsMonitor:
        item = self.monitor(actor, monitor_id)
        self._run(item)
        self.session.commit()
        return item

    def run_due(self) -> int:
        due = self.session.scalars(
            select(OpsMonitor).where(
                OpsMonitor.enabled.is_(True), OpsMonitor.next_check_at <= utc_now()
            )
        ).all()
        for item in due:
            self._run(item)
            self.session.commit()
        return len(due)

    # --- checks ------------------------------------------------------------------------

    def _run(self, item: OpsMonitor) -> None:
        started = time.perf_counter()
        try:
            status, detail = getattr(
                self, f"_check_{'http' if item.kind == 'nodera' else item.kind}"
            )(item)
        except Exception as error:  # an unreachable target is a measurement, not a crash
            status, detail = "down", f"{error.__class__.__name__}: {str(error)[:200]}"
        latency = round((time.perf_counter() - started) * 1000)
        previous = item.last_status
        item.last_status = status
        item.last_detail = detail[:2_000]
        item.last_checked_at = utc_now()
        item.next_check_at = utc_now() + timedelta(minutes=item.interval_minutes)
        self.session.add(
            OpsCheck(
                monitor_id=item.id,
                status=status,
                latency_ms=latency if item.kind in ("http", "nodera") else None,
                detail=detail[:2_000],
            )
        )
        self._incident(item, previous, status, detail)

    def _check_http(self, item: OpsMonitor) -> tuple[str, str]:
        started = time.perf_counter()
        with httpx.Client(timeout=10, transport=self.transport, follow_redirects=True) as client:
            response = client.get(item.target, headers={"User-Agent": "Kiko-Monitor/1.0"})
        elapsed = round((time.perf_counter() - started) * 1000)
        if response.status_code >= 400:
            return "down", f"Respondeu {response.status_code} em {elapsed} ms."
        if elapsed > SLOW_MS:
            return "warning", f"Lento: {elapsed} ms (código {response.status_code})."
        return "up", f"Respondeu {response.status_code} em {elapsed} ms."

    def _days_status(self, item: OpsMonitor, expires: date, what: str) -> tuple[str, str]:
        item.expires_on = expires
        left = (expires - date.today()).days
        if left < 0:
            return "down", f"{what} expirou em {expires:%d/%m/%Y}."
        if left <= item.warn_days:
            return "warning", f"{what} expira em {left} dias ({expires:%d/%m/%Y})."
        return "up", f"{what} válido até {expires:%d/%m/%Y} ({left} dias)."

    def _check_ssl(self, item: OpsMonitor) -> tuple[str, str]:
        host, _, port = item.target.partition(":")
        expires = self.certificate_reader(host, int(port or 443))
        return self._days_status(item, expires.date(), "O certificado SSL")

    def _check_domain(self, item: OpsMonitor) -> tuple[str, str]:
        if item.expires_on is None:
            return "unknown", "Indique a data de renovação do domínio para o Kiko a vigiar."
        return self._days_status(item, item.expires_on, "O domínio")

    def _check_backup(self, item: OpsMonitor) -> tuple[str, str]:
        folder = Path(item.target)
        files = [p for p in folder.glob("*") if p.is_file()] if folder.is_dir() else []
        if not files:
            return "down", "Não há cópias de segurança nesta pasta."
        newest = max(files, key=lambda p: p.stat().st_mtime)
        hours = (time.time() - newest.stat().st_mtime) / 3600
        if hours > 72:
            return "down", f"A cópia mais recente ({newest.name}) tem {hours:.0f} horas."
        if hours > 26:
            return "warning", f"A cópia mais recente ({newest.name}) tem {hours:.0f} horas."
        return "up", f"Cópia recente: {newest.name} ({hours:.0f} h)."

    def _incident(self, item: OpsMonitor, previous: str, status: str, detail: str) -> None:
        open_incident = self.session.scalar(
            select(OpsIncident).where(
                OpsIncident.monitor_id == item.id, OpsIncident.status == "open"
            )
        )
        owner = workspace_owner(self.session, item.workspace_id)
        if status in ("down", "warning") and open_incident is None:
            incident = OpsIncident(
                workspace_id=item.workspace_id,
                monitor_id=item.id,
                severity="critical" if status == "down" else "warning",
                title=f"{item.name}: {'em baixo' if status == 'down' else 'atenção'}",
                detail=detail,
            )
            self.session.add(incident)
            self.session.flush()
            from app.ecosystem.events import emit  # noqa: PLC0415

            emit(
                self.session,
                item.workspace_id,
                "incident.opened",
                incident.title,
                {"monitor_id": str(item.id), "severity": incident.severity, "detail": detail[:500]},
            )
            if owner:
                notify(
                    self.session,
                    item.workspace_id,
                    owner,
                    f"ops-incident:{incident.id}",
                    "ops_incident",
                    incident.title,
                    detail,
                    "/dashboard/operations",
                )
        elif (
            status == "down" and open_incident is not None and open_incident.severity != "critical"
        ):
            open_incident.severity = "critical"
            open_incident.detail = detail
        elif status == "up" and open_incident is not None:
            open_incident.status = "resolved"
            open_incident.resolved_at = utc_now()
            from app.ecosystem.events import emit  # noqa: PLC0415

            emit(
                self.session,
                item.workspace_id,
                "incident.resolved",
                f"{item.name}: resolvido",
                {"monitor_id": str(item.id)},
            )
            if owner and previous != "up":
                notify(
                    self.session,
                    item.workspace_id,
                    owner,
                    f"ops-resolved:{open_incident.id}",
                    "ops_incident",
                    f"{item.name}: resolvido",
                    detail,
                    "/dashboard/operations",
                )
