"""Kiko 0.7 autonomy: goals (local AI plan and review), proactive suggestions, progressive
trust, preference memory, hand-offs, the timeline and voice commands (fake transcriber)."""

from datetime import timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.ai.base import LLMResult
from app.api.routes.autopilot import get_autopilot_enqueue
from app.autonomy.service import TRUST_STREAK, AutonomyService, GoalPlan, GoalReview, PlannedStep
from app.autopilot.service import AutopilotService
from app.core.config import get_settings
from app.core.time import utc_now
from app.ecosystem import speech
from app.main import app
from app.models.autonomy import AgentGoal, Suggestion
from app.models.command import Command
from app.models.productivity import CrmProposal
from tests.fakes import FakeLLMProvider

from .test_marketing_autopilot import team

V1 = "/api/v1"
K = f"{V1}/kiko"


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("INTEGRATION_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("MEDIA_STORAGE_DIR", str(tmp_path / "media"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
    app.dependency_overrides.pop(get_autopilot_enqueue, None)


def run_with(db_session, outcomes):
    provider = FakeLLMProvider([LLMResult(data=o, provider="fake", model="fake") for o in outcomes])

    def enqueue(job_id: str) -> None:
        AutopilotService(db_session).run_job(UUID(job_id), provider)

    app.dependency_overrides[get_autopilot_enqueue] = lambda: enqueue
    return provider


def step(title="Contactar 10 clientes antigos", agent="sales", days=3):
    return PlannedStep(
        title=title, description="Enviar email personalizado", agent_id=agent, due_in_days=days
    )


def create_client(client, headers, name="Cliente Teste"):
    org = client.post(f"{V1}/crm/organizations", headers=headers, json={"name": name})
    assert org.status_code == 201, org.text
    created = client.post(
        f"{V1}/crm/clients", headers=headers, json={"organization_id": org.json()["id"]}
    )
    assert created.status_code == 201, created.text
    return created.json()["id"]


def test_goal_is_planned_reviewed_and_completed(client, db_session) -> None:
    owner, _member, viewer = team(client, db_session, "goals")
    run_with(
        db_session,
        [
            GoalPlan(
                summary="Reativar clientes e propor manutenção",
                steps=[step(), step("Campanha de email", "marketing", 7)],
            ),
            GoalReview(
                assessment="Bom ritmo, faltam propostas",
                on_track=True,
                new_steps=[step("Enviar 3 propostas", "sales", 5)],
            ),
        ],
    )
    denied = client.post(f"{K}/goals", headers=viewer, json={"title": "X", "objective": "y" * 20})
    assert denied.status_code == 403
    created = client.post(
        f"{K}/goals",
        headers=owner,
        json={
            "title": "Faturar mais 20%",
            "objective": "Aumentar a faturação mensal em 20% até março",
            "metric": "Faturação mensal",
            "unit": "€",
            "baseline": "10000",
            "target": "12000",
        },
    )
    assert created.status_code == 201, created.text
    goal_id = created.json()["goal"]["id"]
    goal = client.get(f"{K}/goals/{goal_id}", headers=owner).json()
    assert goal["status"] == "active"
    assert [s["agent_id"] for s in goal["steps"]] == ["sales", "marketing"]

    started = client.post(f"{K}/goal-steps/{goal['steps'][0]['id']}/start", headers=owner)
    assert started.status_code == 200, started.text
    assert started.json()["status"] == "in_progress" and started.json()["command_id"]

    reviewed = client.post(f"{K}/goals/{goal_id}/review", headers=owner)
    assert reviewed.status_code == 202
    goal = client.get(f"{K}/goals/{goal_id}", headers=owner).json()
    assert goal["last_review"].startswith("Bom ritmo") and len(goal["steps"]) == 3

    done = client.post(
        f"{K}/goals/{goal_id}/check-ins", headers=owner, json={"value": "12500", "note": "Dezembro"}
    )
    assert done.json()["status"] == "completed"
    events = client.get(f"{V1}/events", headers=owner).json()["events"]
    assert any(e["event_type"] == "goal.completed" for e in events)


def test_proactive_scan_suggests_follow_up_and_trust_runs_it_alone(client, db_session) -> None:
    owner, member, _viewer = team(client, db_session, "proactive")
    client_id = create_client(client, owner)
    proposal = client.post(
        f"{V1}/crm/proposals",
        headers=owner,
        json={"client_id": client_id, "title": "Website", "amount": "3000"},
    ).json()
    item = db_session.get(CrmProposal, UUID(proposal["id"]))
    item.status = "sent"
    item.sent_at = utc_now() - timedelta(days=10)
    db_session.commit()

    found = client.post(f"{K}/scan", headers=owner)
    assert found.status_code == 202 and found.json()["new_suggestions"] >= 1
    assert client.post(f"{K}/scan", headers=owner).json()["new_suggestions"] == 0  # deduplicated
    pending = client.get(f"{K}/suggestions", headers=owner).json()
    follow_up = next(s for s in pending if s["kind"] == "follow_up")

    accepted = client.post(
        f"{K}/suggestions/{follow_up['id']}/decision", headers=owner, json={"accept": True}
    )
    assert accepted.status_code == 200 and accepted.json()["status"] == "accepted"
    again = client.post(
        f"{K}/suggestions/{follow_up['id']}/decision", headers=owner, json={"accept": True}
    )
    assert again.status_code == 409

    # Members cannot change trust; managers can, and only for allowed kinds.
    assert (
        client.put(f"{K}/policies/follow_up", headers=member, json={"mode": "auto"}).status_code
        == 403
    )
    assert (
        client.put(f"{K}/policies/trust_upgrade", headers=owner, json={"mode": "auto"}).status_code
        == 409
    )
    policy = client.put(
        f"{K}/policies/follow_up",
        headers=owner,
        json={"mode": "auto", "max_per_day": 1, "active_from_hour": 0, "active_to_hour": 24},
    )
    assert policy.status_code == 200, policy.text
    service = AutonomyService(db_session)
    workspace_id = UUID(client.get(f"{V1}/auth/me", headers=owner).json()["active_workspace_id"])
    first = service.suggest(
        workspace_id,
        None,
        kind="follow_up",
        dedupe_key="t1",
        title="Follow-up A",
        rationale="r",
        action={"type": "none", "payload": {}},
    )
    second = service.suggest(
        workspace_id,
        None,
        kind="follow_up",
        dedupe_key="t2",
        title="Follow-up B",
        rationale="r",
        action={"type": "none", "payload": {}},
    )
    db_session.commit()
    assert first.status == "auto_executed"
    assert second.status == "pending"  # daily limit reached


def test_dismissal_with_reason_is_remembered_and_used_in_prompts(client, db_session) -> None:
    owner, _member, _viewer = team(client, db_session, "memory")
    workspace_id = UUID(client.get(f"{V1}/auth/me", headers=owner).json()["active_workspace_id"])
    item = AutonomyService(db_session).suggest(
        workspace_id,
        None,
        kind="follow_up",
        dedupe_key="m1",
        title="Ligar ao cliente",
        rationale="r",
        action={"type": "none", "payload": {}},
    )
    db_session.commit()
    client.post(
        f"{K}/suggestions/{item.id}/decision",
        headers=owner,
        json={"accept": False, "note": "Nunca ligar a clientes antes das 10h"},
    )
    memory = client.get(f"{K}/preferences", headers=owner).json()
    assert any("10h" in m["content"] and m["category"] == "dislike" for m in memory)
    added = client.post(
        f"{K}/preferences",
        headers=owner,
        json={"category": "writing_style", "content": "Tratar clientes por você"},
    )
    assert added.status_code == 201
    context = AutonomyService(db_session).preference_context(workspace_id, None)
    assert "você" in context and "10h" in context
    assert client.delete(f"{K}/preferences/{added.json()['id']}", headers=owner).status_code == 204


def test_trust_offer_is_single_and_accepting_it_sets_auto(client, db_session) -> None:
    owner, member, _viewer = team(client, db_session, "streak")
    me = client.get(f"{V1}/auth/me", headers=owner).json()
    workspace_id, user_id = UUID(me["active_workspace_id"]), UUID(me["id"])
    service = AutonomyService(db_session)
    # Without a streak of real approvals nothing is offered.
    service.record_tool_decision(user_id, workspace_id, "email.reply")
    assert (
        db_session.scalars(select(Suggestion).where(Suggestion.kind == "trust_upgrade")).all() == []
    )
    for _ in range(3):
        service.offer_trust(
            workspace_id, "tool:email.reply", f"Aprovaste as últimas {TRUST_STREAK}"
        )
    db_session.commit()
    offers = db_session.scalars(select(Suggestion).where(Suggestion.kind == "trust_upgrade")).all()
    assert len(offers) == 1
    denied = client.post(
        f"{K}/suggestions/{offers[0].id}/decision", headers=member, json={"accept": True}
    )
    assert denied.status_code == 403
    accepted = client.post(
        f"{K}/suggestions/{offers[0].id}/decision", headers=owner, json={"accept": True}
    )
    assert accepted.status_code == 200, accepted.text
    policies = client.get(f"{K}/policies", headers=owner).json()
    assert any(p["action_kind"] == "tool:email.reply" and p["mode"] == "auto" for p in policies)


def test_handoff_creates_command_and_timeline_explains_it(client, db_session) -> None:
    owner, _member, _viewer = team(client, db_session, "handoff")
    me = client.get(f"{V1}/auth/me", headers=owner).json()
    service = AutonomyService(db_session)
    item = service.handoff(
        UUID(me["active_workspace_id"]),
        UUID(me["id"]),
        source="sales",
        target="finance",
        trigger="opportunity_won",
        summary="Faturar adjudicação do website",
        context={"cliente": "ACME"},
        dedupe_key="h1",
    )
    db_session.commit()
    assert db_session.get(Command, item.command_id).input.startswith(
        "[Passagem de Vendas para Financeiro]"
    )
    assert (
        service.handoff(
            UUID(me["active_workspace_id"]),
            UUID(me["id"]),
            source="sales",
            target="finance",
            trigger="x",
            summary="duplicado",
            dedupe_key="h1",
        ).id
        == item.id
    )
    handoffs = client.get(f"{K}/handoffs", headers=owner).json()
    assert len(handoffs) == 1
    timeline = client.get(f"{K}/timeline", headers=owner).json()
    assert any(e["kind"] == "handoff" and "Financeiro" in e["title"] for e in timeline)


def test_voice_command_is_transcribed_locally(client, db_session, monkeypatch) -> None:
    owner, _member, viewer = team(client, db_session, "voice")
    monkeypatch.setattr(
        speech, "TRANSCRIBER", lambda path, language: ("Marca reunião com a ACME amanhã", 3)
    )
    files = {"audio": ("nota.webm", b"fake-audio", "audio/webm")}
    assert client.post(f"{K}/voice", headers=viewer, files=files).status_code == 403
    heard = client.post(f"{K}/voice", headers=owner, files=files, data={"create": "true"})
    assert heard.status_code == 200, heard.text
    body = heard.json()
    assert body["text"].startswith("Marca reunião") and body["command_id"]
    assert db_session.get(Command, UUID(body["command_id"])).input.startswith("[Pedido por voz]")


def test_goals_are_isolated_between_workspaces(client, db_session) -> None:
    owner, _m, _v = team(client, db_session, "iso-a")
    other, _m2, _v2 = team(client, db_session, "iso-b")
    run_with(db_session, [GoalPlan(summary="Plano simples de teste", steps=[step()])])
    goal_id = client.post(
        f"{K}/goals",
        headers=owner,
        json={"title": "Objetivo A", "objective": "Objetivo privado da equipa A"},
    ).json()["goal"]["id"]
    assert client.get(f"{K}/goals/{goal_id}", headers=other).status_code == 404
    assert client.get(f"{K}/goals", headers=other).json() == []
    assert db_session.get(AgentGoal, UUID(goal_id)).target is None
    assert Decimal("1") == Decimal(1)
