"""Kiko 0.7 business agents: operations monitoring (MOCK transports), finance (invoices with
simulated and mocked certified providers), project time and reports, and support tickets."""

import os
import time
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import httpx
import pytest
from cryptography.fernet import Fernet

from app.ai.base import LLMResult
from app.api.routes.autopilot import get_autopilot_enqueue
from app.autopilot.service import AutopilotService
from app.business.operations import OperationsService
from app.business.projects import ReportText
from app.business.support import SuggestedReply
from app.connectors import invoicing
from app.core.config import get_settings
from app.main import app
from app.models.business import OpsMonitor
from app.models.command import Command
from tests.fakes import FakeLLMProvider

from .test_kiko_autonomy import create_client
from .test_marketing_autopilot import team

V1 = "/api/v1"


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("INTEGRATION_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("MEDIA_STORAGE_DIR", str(tmp_path / "media"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
    invoicing.TRANSPORT = None
    app.dependency_overrides.pop(get_autopilot_enqueue, None)


def run_with(db_session, outcomes):
    provider = FakeLLMProvider([LLMResult(data=o, provider="fake", model="fake") for o in outcomes])

    def enqueue(job_id: str) -> None:
        AutopilotService(db_session).run_job(UUID(job_id), provider)

    app.dependency_overrides[get_autopilot_enqueue] = lambda: enqueue


def actor_of(client, db_session, headers):
    from app.autonomy.common import actor_for  # noqa: PLC0415
    from app.models.user import User  # noqa: PLC0415

    me = client.get(f"{V1}/auth/me", headers=headers).json()
    return actor_for(db_session, db_session.get(User, UUID(me["id"])))


# --- operations ---------------------------------------------------------------------------


def test_backup_monitor_opens_and_resolves_incident(client, db_session, tmp_path) -> None:
    owner, member, _viewer = team(client, db_session, "ops-backup")
    folder = tmp_path / "backups"
    folder.mkdir()
    old = folder / "db-old.sql.gz"
    old.write_bytes(b"x")
    stale = time.time() - 80 * 3600
    os.utime(old, (stale, stale))
    body = {"name": "Backups Nodera", "kind": "backup", "target": str(folder)}
    assert client.post(f"{V1}/ops/monitors", headers=member, json=body).status_code == 403
    created = client.post(f"{V1}/ops/monitors", headers=owner, json=body)
    assert created.status_code == 201, created.text
    monitor_id = created.json()["id"]

    down = client.post(f"{V1}/ops/monitors/{monitor_id}/check", headers=owner).json()
    assert down["last_status"] == "down"
    overview = client.get(f"{V1}/ops/overview", headers=owner).json()
    assert len(overview["incidents"]) == 1 and overview["incidents"][0]["severity"] == "critical"

    (folder / "db-new.sql.gz").write_bytes(b"y")
    up = client.post(f"{V1}/ops/monitors/{monitor_id}/check", headers=owner).json()
    assert up["last_status"] == "up"
    assert client.get(f"{V1}/ops/incidents", headers=owner).json() == []
    kinds = [e["event_type"] for e in client.get(f"{V1}/events", headers=owner).json()["events"]]
    assert "incident.opened" in kinds and "incident.resolved" in kinds
    assert len(client.get(f"{V1}/ops/monitors/{monitor_id}/checks", headers=owner).json()) == 2


def test_http_and_ssl_monitors_use_injected_transport(client, db_session) -> None:
    owner, _m, _v = team(client, db_session, "ops-http")
    actor = actor_of(client, db_session, owner)
    service = OperationsService(
        db_session,
        transport=httpx.MockTransport(lambda request: httpx.Response(503)),
        certificate_reader=lambda host, port: datetime.now().astimezone() + timedelta(days=10),
    )
    site = service.create_monitor(
        actor, {"name": "Site", "kind": "http", "target": "https://cliente.pt"}
    )
    cert = service.create_monitor(
        actor, {"name": "SSL", "kind": "ssl", "target": "https://cliente.pt/x"}
    )
    assert cert.target == "cliente.pt"
    assert service.run_due() == 2
    assert db_session.get(OpsMonitor, site.id).last_status == "down"
    assert db_session.get(OpsMonitor, cert.id).last_status == "warning"
    with pytest.raises(Exception, match="cannot be monitored"):
        service.create_monitor(
            actor, {"name": "Meta", "kind": "http", "target": "http://169.254.169.254/"}
        )


# --- finance ------------------------------------------------------------------------------


def test_invoice_lifecycle_with_simulation_and_permissions(client, db_session) -> None:
    owner, member, viewer = team(client, db_session, "fin-sim")
    client_id = create_client(client, owner)
    body = {
        "client_id": client_id,
        "description": "Website institucional",
        "amount": "2500.00",
        "provider": "simulation",
    }
    assert client.post(f"{V1}/finance/invoices", headers=viewer, json=body).status_code == 403
    draft = client.post(f"{V1}/finance/invoices", headers=member, json=body)
    assert draft.status_code == 201, draft.text
    invoice = draft.json()
    assert (
        invoice["number"].startswith(f"KIKO-{date.today().year}/") and invoice["status"] == "draft"
    )
    assert (
        client.post(f"{V1}/finance/invoices/{invoice['id']}/issue", headers=member).status_code
        == 403
    )
    issued = client.post(f"{V1}/finance/invoices/{invoice['id']}/issue", headers=owner).json()
    assert issued["status"] == "issued" and issued["external_id"].startswith("sim-")
    assert (
        client.patch(
            f"{V1}/finance/invoices/{invoice['id']}", headers=owner, json={"amount": "1"}
        ).status_code
        == 409
    )
    paid = client.post(f"{V1}/finance/invoices/{invoice['id']}/paid", headers=owner, json={}).json()
    assert paid["status"] == "paid"
    client.post(
        f"{V1}/finance/expenses",
        headers=owner,
        json={
            "description": "Alojamento",
            "amount": "40",
            "spent_on": str(date.today()),
            "recurrence": "monthly",
        },
    )
    overview = client.get(f"{V1}/finance/overview", headers=owner).json()
    assert overview["paid_this_month"] == 2500.0 and overview["monthly_fixed_costs"] == 40.0
    events = [e["event_type"] for e in client.get(f"{V1}/events", headers=owner).json()["events"]]
    assert events.count("invoice.issued") == 1 and events.count("invoice.paid") == 1


def test_invoicexpress_live_issue_uses_certified_api(client, db_session) -> None:
    owner, _m, _v = team(client, db_session, "fin-ix")
    client_id = create_client(client, owner, "ACME Lda")
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        if request.url.path.endswith("/invoices.json"):
            return httpx.Response(201, json={"invoice": {"id": 991}})
        return httpx.Response(
            200,
            json={
                "invoice": {
                    "id": 991,
                    "inverted_sequence_number": "FT 2026/12",
                    "permalink": "https://x/p",
                }
            },
        )

    invoicing.TRANSPORT = httpx.MockTransport(handler)
    account = client.post(
        f"{V1}/connectors",
        headers=owner,
        json={
            "provider": "invoicexpress",
            "name": "Faturação",
            "mode": "live",
            "settings": {"account_name": "pixart"},
            "credentials": {"api_key": "test-key"},
        },
    )
    assert account.status_code == 201, account.text
    assert "encrypted_credentials" not in account.json()
    invoice = client.post(
        f"{V1}/finance/invoices",
        headers=owner,
        json={
            "client_id": client_id,
            "description": "Manutenção",
            "amount": "100",
            "provider": "invoicexpress",
        },
    ).json()
    issued = client.post(f"{V1}/finance/invoices/{invoice['id']}/issue", headers=owner).json()
    assert issued["number"] == "FT 2026/12" and issued["external_id"] == "991"
    assert seen == [("POST", "/invoices.json"), ("PUT", "/invoices/991/change-state.json")]


# --- projects -----------------------------------------------------------------------------


def test_project_time_and_reports(client, db_session) -> None:
    owner, _m, viewer = team(client, db_session, "prj")
    project = client.post(f"{V1}/projects", headers=owner, json={"name": "Loja online ACME"})
    assert project.status_code == 201, project.text
    project_id = project.json()["id"]
    entry = {"minutes": 90, "spent_on": str(date.today()), "description": "Design da homepage"}
    assert (
        client.post(f"{V1}/project-work/{project_id}/time", headers=viewer, json=entry).status_code
        == 403
    )
    assert (
        client.post(f"{V1}/project-work/{project_id}/time", headers=owner, json=entry).status_code
        == 201
    )
    work = client.get(f"{V1}/project-work/{project_id}", headers=owner).json()
    assert work["summary"]["hours_week"] == 1.5 and len(work["time_entries"]) == 1
    report = client.post(f"{V1}/project-work/{project_id}/reports", headers=owner)
    assert report.status_code == 201 and "1.5" in report.json()["content"]
    run_with(
        db_session,
        [ReportText(summary="Semana produtiva: homepage desenhada, próxima etapa catálogo.")],
    )
    assert (
        client.post(f"{V1}/project-work/{project_id}/reports/ai", headers=owner).status_code == 202
    )
    reports = client.get(f"{V1}/project-work/{project_id}", headers=owner).json()["reports"]
    assert any(r["generated_by"] != "template" for r in reports)


# --- support ------------------------------------------------------------------------------


def test_ticket_reply_ai_suggestion_and_sla(client, db_session) -> None:
    owner, _m, viewer = team(client, db_session, "sup")
    body = {
        "subject": "Site em baixo",
        "body": "O site não abre desde manhã",
        "priority": "urgent",
        "channel": "email",
        "requester": "cliente@acme.pt",
    }
    assert client.post(f"{V1}/support/tickets", headers=viewer, json=body).status_code == 403
    ticket = client.post(f"{V1}/support/tickets", headers=owner, json=body)
    assert ticket.status_code == 201, ticket.text
    ticket = ticket.json()
    assert ticket["number"] == 1 and ticket["sla_due_at"]
    listing = client.get(f"{V1}/support/tickets", headers=owner).json()
    assert listing["stats"]["active"] == 1

    run_with(
        db_session,
        [
            SuggestedReply(
                reply="Olá! Estamos a verificar o alojamento e voltamos já.", confidence=0.7
            )
        ],
    )
    assert (
        client.post(f"{V1}/support/tickets/{ticket['id']}/suggest", headers=owner).status_code
        == 202
    )
    detail = client.get(f"{V1}/support/tickets/{ticket['id']}", headers=owner).json()
    assert detail["suggested_reply"].startswith("Olá!") and detail["status"] == "open"

    replied = client.post(
        f"{V1}/support/tickets/{ticket['id']}/replies",
        headers=owner,
        json={"body": detail["suggested_reply"]},
    )
    assert replied.status_code == 201
    commands = db_session.query(Command).all()
    assert any("pedido de suporte #1" in c.input for c in commands)  # sending needs approval
    resolved = client.patch(
        f"{V1}/support/tickets/{ticket['id']}", headers=owner, json={"status": "resolved"}
    )
    assert resolved.json()["resolved_at"]
    kinds = [e["event_type"] for e in client.get(f"{V1}/events", headers=owner).json()["events"]]
    assert "ticket.created" in kinds and "ticket.resolved" in kinds
    assert Decimal(1) == 1
