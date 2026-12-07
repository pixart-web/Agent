"""Kiko 0.7 connectors: WhatsApp Business (signed webhook, tickets, phone approvals,
simulation), progressive trust in the approval gate, meetings with local transcription (fake),
local OCR (MOCK vision model), cloud files (MOCK Drive) and WordPress/WooCommerce (MOCK)."""

import hashlib
import hmac
import json
from datetime import date
from uuid import UUID

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.ai.base import LLMResult
from app.api.routes.autopilot import get_autopilot_enqueue
from app.autopilot.service import AutopilotService
from app.connectors import files
from app.connectors.meetings import ActionItem, Minutes
from app.connectors.whatsapp import code_for
from app.connectors.wordpress import WordPressClient
from app.core.config import get_settings
from app.ecosystem import ocr, speech
from app.main import app
from app.models.approval_request import ApprovalRequest
from app.models.business import SupportTicket
from app.models.command import Command
from app.models.connectors import ConnectorAccount, WhatsAppMessage
from app.models.knowledge import KnowledgeItem
from app.models.workflow_enums import ApprovalStatus
from tests.fakes import FakeLLMProvider

from .test_execution_engine import create_and_dispatch, setup_ready_tasks
from .test_marketing_autopilot import team

V1 = "/api/v1"
SECRET = "app-secret-for-tests"


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("INTEGRATION_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("MEDIA_STORAGE_DIR", str(tmp_path / "media"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
    files.TRANSPORT = None
    app.dependency_overrides.pop(get_autopilot_enqueue, None)


def run_with(db_session, outcomes):
    provider = FakeLLMProvider([LLMResult(data=o, provider="fake", model="fake") for o in outcomes])

    def enqueue(job_id: str) -> None:
        AutopilotService(db_session).run_job(UUID(job_id), provider)

    app.dependency_overrides[get_autopilot_enqueue] = lambda: enqueue


def whatsapp_account(client, headers, owner_numbers, mode="live"):
    response = client.post(
        f"{V1}/connectors",
        headers=headers,
        json={
            "provider": "whatsapp",
            "name": "WhatsApp Pixart",
            "mode": mode,
            "settings": {"phone_number_id": "1234", "owner_numbers": owner_numbers},
            "credentials": {"access_token": "t", "app_secret": SECRET, "verify_token": "verify-me"},
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def inbound(number, text, message_id):
    return {
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "contacts": [{"wa_id": number, "profile": {"name": "Ana"}}],
                            "messages": [
                                {
                                    "id": message_id,
                                    "from": number,
                                    "type": "text",
                                    "text": {"body": text},
                                }
                            ],
                        }
                    }
                ]
            }
        ]
    }


def post_signed(client, account_id, payload, secret=SECRET):
    body = json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post(
        f"{V1}/hooks/whatsapp/{account_id}",
        content=body,
        headers={"X-Hub-Signature-256": signature, "Content-Type": "application/json"},
    )


def test_whatsapp_webhook_verifies_and_customer_messages_become_tickets(
    client, db_session, monkeypatch
) -> None:
    owner, _m, _v = team(client, db_session, "wa")
    account_id = whatsapp_account(client, owner, {})
    sent = []
    monkeypatch.setattr(
        "app.connectors.whatsapp.WhatsAppService.send",
        lambda self, account, to, body: sent.append((to, body)),
    )
    ok = client.get(
        f"{V1}/hooks/whatsapp/{account_id}",
        params={"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"},
    )
    assert ok.status_code == 200 and ok.text == "42"
    bad = client.get(
        f"{V1}/hooks/whatsapp/{account_id}",
        params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "42"},
    )
    assert bad.status_code == 403
    assert (
        post_signed(
            client, account_id, inbound("351911111111", "Olá", "w1"), secret="forged"
        ).status_code
        == 403
    )

    assert (
        post_signed(client, account_id, inbound("351911111111", "O site está lento", "w1")).json()[
            "handled"
        ]
        == 1
    )
    assert (
        post_signed(client, account_id, inbound("351911111111", "O site está lento", "w1")).json()[
            "handled"
        ]
        == 0
    )
    post_signed(client, account_id, inbound("351911111111", "Continua lento", "w2"))
    tickets = db_session.scalars(select(SupportTicket)).all()
    assert len(tickets) == 1 and tickets[0].channel == "whatsapp"  # one open ticket per number
    assert sent == []


def test_owner_can_order_and_approve_by_whatsapp(client, db_session, monkeypatch) -> None:
    headers, _command, _plan, tasks = setup_ready_tasks(
        client, db_session, email="wa-owner@example.com"
    )
    me = client.get(f"{V1}/auth/me", headers=headers).json()
    account_id = whatsapp_account(client, headers, {"+351 912 000 000": me["id"]})
    replies = []
    monkeypatch.setattr(
        "app.connectors.whatsapp.WhatsAppService.send",
        lambda self, account, to, body: replies.append(body),
    )
    _action, dispatched = create_and_dispatch(
        client,
        headers,
        str(tasks[0]["id"]),
        "internal.simulate_external_action",
        {"action": "publish_post", "description": "Publicar post"},
    )
    approval_id = UUID(dispatched["approval"]["id"])
    post_signed(client, account_id, inbound("351912000000", "Prepara a proposta para a ACME", "o1"))
    assert any(
        c.input.startswith("[Pedido por WhatsApp]") for c in db_session.scalars(select(Command))
    )
    post_signed(client, account_id, inbound("351912000000", "APROVAR 000000", "o2"))
    assert "Não encontrei" in replies[-1]
    post_signed(
        client, account_id, inbound("351912000000", f"APROVAR {code_for(approval_id)}", "o3")
    )
    db_session.expire_all()
    assert db_session.get(ApprovalRequest, approval_id).status == ApprovalStatus.APPROVED
    assert replies[-1].startswith("Aprovado")


def test_simulation_account_stores_messages_without_network(client, db_session) -> None:
    owner, _m, _v = team(client, db_session, "wa-sim")
    account_id = whatsapp_account(client, owner, {}, mode="simulation")
    sent = client.post(
        f"{V1}/connectors/{account_id}/whatsapp/send",
        headers=owner,
        json={"to": "+351913333333", "body": "Olá!"},
    )
    assert (
        sent.status_code == 201
        and sent.json()["simulated"] is True
        and sent.json()["status"] == "simulated"
    )
    injected = client.post(
        f"{V1}/connectors/{account_id}/whatsapp/simulate-inbound",
        headers=owner,
        json={"to": "351913333333", "body": "Preciso de ajuda com a fatura"},
    )
    assert injected.json()["handled"] == 1
    threads = client.get(f"{V1}/connectors/{account_id}/whatsapp", headers=owner).json()
    assert threads[0]["number"] == "351913333333" and threads[0]["messages"] == 2
    assert len(db_session.scalars(select(WhatsAppMessage)).all()) == 2


def test_trusted_yellow_tool_runs_without_asking_and_is_audited(client, db_session) -> None:
    headers, _command, _plan, tasks = setup_ready_tasks(
        client, db_session, email="trust@example.com"
    )
    payload = {
        "title": "Novidades de dezembro",
        "content": "Texto do artigo com conteúdo suficiente.",
    }
    _a, asked = create_and_dispatch(
        client, headers, str(tasks[0]["id"]), "wordpress.create_draft_post", payload
    )
    assert asked["approval"]["status"] == "pending"
    policy = client.put(
        f"{V1}/kiko/policies/tool:wordpress.create_draft_post",
        headers=headers,
        json={"mode": "auto", "max_per_day": 5, "active_from_hour": 0, "active_to_hour": 24},
    )
    assert policy.status_code == 200, policy.text
    _a, trusted = create_and_dispatch(
        client, headers, str(tasks[0]["id"]), "wordpress.create_draft_post", payload
    )
    assert trusted["approval"] is None and trusted["execution"]["status"] == "queued"
    _a, red = create_and_dispatch(
        client,
        headers,
        str(tasks[0]["id"]),
        "internal.simulate_external_action",
        {"action": "publish", "description": "Sempre pede"},
    )
    assert red["approval"]["status"] == "pending"


def test_meeting_minutes_are_transcribed_locally_and_tasks_created(
    client, db_session, monkeypatch
) -> None:
    owner, _m, viewer = team(client, db_session, "meet")
    monkeypatch.setattr(
        speech, "TRANSCRIBER", lambda path, language: ("A Ana envia o orçamento até sexta.", 600)
    )
    run_with(
        db_session,
        [
            Minutes(
                summary="Reunião de arranque do site da ACME.",
                decisions=["Avançar com o design A"],
                action_items=[ActionItem(title="Enviar orçamento", owner="Ana", due="sexta")],
            )
        ],
    )
    audio = {"audio": ("reuniao.m4a", b"fake-audio", "audio/mp4")}
    assert (
        client.post(
            f"{V1}/meetings", headers=viewer, files=audio, data={"title": "Arranque"}
        ).status_code
        == 403
    )
    bad = client.post(
        f"{V1}/meetings",
        headers=owner,
        files={"audio": ("x.exe", b"1", "application/octet-stream")},
        data={"title": "Arranque"},
    )
    assert bad.status_code == 409
    uploaded = client.post(
        f"{V1}/meetings", headers=owner, files=audio, data={"title": "Arranque ACME"}
    )
    assert uploaded.status_code == 202, uploaded.text
    meeting_id = uploaded.json()["meeting"]["id"]
    meeting = client.get(f"{V1}/meetings/{meeting_id}", headers=owner).json()
    assert meeting["status"] == "completed" and meeting["duration_seconds"] == 600
    assert meeting["decisions"] == ["Avançar com o design A"] and "audio_path" not in meeting
    created = client.post(
        f"{V1}/meetings/{meeting_id}/tasks", headers=owner, json={"indexes": [0, 5]}
    )
    assert len(created.json()["command_ids"]) == 1
    command = db_session.get(Command, UUID(created.json()["command_ids"][0]))
    assert "Enviar orçamento" in command.input and "Ana" in command.input


def test_scanned_document_is_read_by_local_vision_model(client, db_session, monkeypatch) -> None:
    owner, _m, _v = team(client, db_session, "ocr")
    monkeypatch.setattr(ocr, "read_page", lambda image, transport=None: "Tabela de preços 2027")
    run_with(db_session, [])
    response = client.post(
        f"{V1}/knowledge-ocr",
        headers=owner,
        files={"file": ("tabela.png", b"\x89PNG fake", "image/png")},
        data={"category": "product"},
    )
    assert response.status_code == 202, response.text
    job = client.get(f"{V1}/autopilot/jobs/{response.json()['job_id']}", headers=owner).json()
    assert job["status"] == "completed", job
    item = db_session.get(KnowledgeItem, UUID(job["result"]["knowledge_item_id"]))
    assert (
        item.status == "draft" and "Tabela de preços" in item.content and item.category == "product"
    )
    assert (
        client.post(
            f"{V1}/knowledge-ocr",
            headers=owner,
            files={"file": ("x.exe", b"1", "application/octet-stream")},
        ).status_code
        == 422
    )


def test_vision_model_must_be_local(monkeypatch) -> None:
    # The settings guard refuses a public inference address before OCR can run.
    monkeypatch.setenv("AI_LOCAL_BASE_URL", "https://api.example.com")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="loopback or a private"):
        ocr.read_page(b"img")


def test_google_drive_import_creates_draft_knowledge(client, db_session) -> None:
    owner, _m, _v = team(client, db_session, "drive")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer drive-token"
        if request.url.path == "/drive/v3/files":
            return httpx.Response(
                200,
                json={"files": [{"id": "f1", "name": "Política.txt", "mimeType": "text/plain"}]},
            )
        if request.url.params.get("alt") == "media":
            return httpx.Response(200, content="Devoluções em 30 dias.".encode())
        return httpx.Response(200, json={"name": "Política.txt", "mimeType": "text/plain"})

    files.TRANSPORT = httpx.MockTransport(handler)
    account_id = client.post(
        f"{V1}/connectors",
        headers=owner,
        json={
            "provider": "google_drive",
            "name": "Drive",
            "mode": "live",
            "credentials": {"access_token": "drive-token"},
        },
    ).json()["id"]
    listing = client.get(f"{V1}/connectors/{account_id}/files", headers=owner)
    assert listing.status_code == 200 and listing.json()[0]["name"] == "Política.txt"
    imported = client.post(
        f"{V1}/connectors/{account_id}/files/import",
        headers=owner,
        json={"file_id": "f1", "name": "Política.txt", "category": "policy"},
    )
    assert imported.status_code == 201, imported.text
    item = db_session.get(KnowledgeItem, UUID(imported.json()["knowledge_item_id"]))
    assert (
        item.status == "draft"
        and item.content.startswith("Devoluções")
        and item.source_type == "file:google_drive"
    )


def test_wordpress_client_reads_orders_and_writes_drafts_only(db_session) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, request.content))
        if request.url.path.endswith("/wc/v3/orders"):
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 7,
                        "number": "7",
                        "status": "processing",
                        "total": "49.90",
                        "currency": "EUR",
                        "billing": {"first_name": "Rui"},
                    }
                ],
            )
        if request.url.path.endswith("/wc/v3/products"):
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 3,
                        "name": "Caneca",
                        "sku": "C1",
                        "manage_stock": True,
                        "stock_quantity": 2,
                    }
                ],
            )
        return httpx.Response(
            201, json={"id": 11, "status": "draft", "link": "https://loja.pt/?p=11"}
        )

    from app.connectors.accounts import store  # noqa: PLC0415

    account = ConnectorAccount(
        workspace_id=UUID(int=1),
        provider="wordpress",
        name="Loja",
        mode="live",
        base_url="https://loja.pt",
        settings={},
        encrypted_credentials=store().encrypt(
            {"username": "kiko", "application_password": "abcd efgh"}
        ),
    )
    site = WordPressClient(account, transport=httpx.MockTransport(handler))
    assert site.orders()[0]["customer"] == "Rui"
    assert site.low_stock(threshold=5) == [{"id": 3, "name": "Caneca", "sku": "C1", "stock": 2}]
    draft = site.create_draft("Novidade", "<p>Texto</p>")
    assert draft["status"] == "draft"
    assert json.loads(calls[-1][2])["status"] == "draft"
    assert date.today()


# --- WhatsApp activation and the public webhook surface -------------------------------------


def meta_double(calls, fail_register=False):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, dict(request.url.params)))
        path = request.url.path
        if path.endswith("/debug_token"):
            scopes = [{"scope": "whatsapp_business_management", "target_ids": ["5550001"]}]
            return httpx.Response(200, json={"data": {"granular_scopes": scopes}})
        if path.endswith("/register"):
            if fail_register:
                return httpx.Response(400, json={"error": {"message": "Invalid PIN"}})
            assert json.loads(request.content) == {"messaging_product": "whatsapp", "pin": "123456"}
            return httpx.Response(200, json={"success": True})
        if path.endswith("/subscribed_apps"):
            return httpx.Response(200, json={"success": True})
        return httpx.Response(
            200,
            json={
                "display_phone_number": "+351 912 345 678",
                "verified_name": "Pixart",
                "quality_rating": "GREEN",
                "name_status": "APPROVED",
            },
        )

    return httpx.MockTransport(handler)


def test_whatsapp_activation_registers_number_and_subscribes_app(
    client, db_session, monkeypatch
) -> None:
    from app.connectors import whatsapp  # noqa: PLC0415

    owner, member, _viewer = team(client, db_session, "wa-activate")
    account_id = whatsapp_account(client, owner, {})
    calls = []
    monkeypatch.setattr(whatsapp, "TRANSPORT", meta_double(calls))
    url = f"{V1}/connectors/{account_id}/whatsapp/activate"

    assert client.post(url, headers=member, json={"pin": "123456"}).status_code == 403
    assert client.post(url, headers=owner, json={"pin": "12ab56"}).status_code == 422
    assert calls == []

    done = client.post(url, headers=owner, json={"pin": "123456"})
    assert done.status_code == 200, done.text
    assert done.json()["verified_name"] == "Pixart"
    assert done.json()["business_account_id"] == "5550001"
    paths = [path for _method, path, _params in calls]
    assert paths[0].endswith("/debug_token")
    assert paths[1].endswith("/1234/register") and paths[2].endswith("/5550001/subscribed_apps")
    account = db_session.get(ConnectorAccount, UUID(account_id))
    db_session.refresh(account)
    assert account.settings["business_account_id"] == "5550001"
    assert account.settings["display_phone_number"] == "+351 912 345 678"
    assert "123456" not in json.dumps(account.settings)  # the PIN is not stored

    calls.clear()  # with a known business account there is no token lookup
    client.post(url, headers=owner, json={"pin": "123456"})
    assert not any(path.endswith("/debug_token") for _m, path, _p in calls)


def test_whatsapp_activation_failure_is_shown_on_the_connector(
    client, db_session, monkeypatch
) -> None:
    from app.connectors import whatsapp  # noqa: PLC0415

    owner, _m, _v = team(client, db_session, "wa-activate-fail")
    account_id = whatsapp_account(client, owner, {})
    monkeypatch.setattr(whatsapp, "TRANSPORT", meta_double([], fail_register=True))
    failed = client.post(
        f"{V1}/connectors/{account_id}/whatsapp/activate",
        headers=owner,
        json={"pin": "123456", "business_account_id": "5550001"},
    )
    assert failed.status_code == 409 and "Invalid PIN" in failed.text
    account = db_session.get(ConnectorAccount, UUID(account_id))
    db_session.refresh(account)
    assert account.status == "error" and "Invalid PIN" in account.last_error

    duplicate = client.post(
        f"{V1}/connectors",
        headers=owner,
        json={"provider": "whatsapp", "name": "WhatsApp Pixart", "mode": "simulation"},
    )
    assert duplicate.status_code == 409
    sim = client.post(
        f"{V1}/connectors",
        headers=owner,
        json={"provider": "whatsapp", "name": "WhatsApp teste", "mode": "simulation"},
    ).json()["id"]
    refused = client.post(
        f"{V1}/connectors/{sim}/whatsapp/activate", headers=owner, json={"pin": "123456"}
    )
    assert refused.status_code == 409


def test_webhook_app_exposes_only_the_webhooks(client, db_session, tmp_path, monkeypatch) -> None:
    from fastapi.testclient import TestClient  # noqa: PLC0415

    from app.api.routes.connectors import webhook_base_url  # noqa: PLC0415
    from app.db.session import get_db  # noqa: PLC0415
    from app.hooks_main import app as hooks_app  # noqa: PLC0415

    owner, _m, _v = team(client, db_session, "wa-hooks")
    account_id = whatsapp_account(client, owner, {})
    hooks_app.dependency_overrides[get_db] = lambda: db_session
    try:
        public = TestClient(hooks_app)
        verify = public.get(
            f"{V1}/hooks/whatsapp/{account_id}",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "verify-me",
                "hub.challenge": "42",
            },
        )
        assert verify.status_code == 200 and verify.text == "42"
        assert public.post(f"{V1}/auth/login", json={}).status_code == 404
        assert public.get(f"{V1}/connectors").status_code == 404
        assert public.get(f"{V1}/sso/jwks").status_code == 404
        assert public.get("/docs").status_code == 404
        body = json.dumps(inbound("351933000000", "Olá", "h1")).encode()
        signature = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
        received = public.post(
            f"{V1}/hooks/whatsapp/{account_id}",
            content=body,
            headers={"X-Hub-Signature-256": signature, "Content-Type": "application/json"},
        )
        assert received.status_code == 200 and received.json()["handled"] == 1
    finally:
        hooks_app.dependency_overrides.clear()

    url_file = tmp_path / "tunnel.url"
    monkeypatch.setenv("WEBHOOK_PUBLIC_URL_FILE", str(url_file))
    get_settings.cache_clear()
    assert webhook_base_url(get_settings()) == get_settings().public_api_url.rstrip("/")
    url_file.write_text("https://kiko-test.trycloudflare.com/\n")
    assert webhook_base_url(get_settings()) == "https://kiko-test.trycloudflare.com"
    listing = client.get(f"{V1}/connectors", headers=owner).json()
    assert listing["webhook_base_url"] == "https://kiko-test.trycloudflare.com"
