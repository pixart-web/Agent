"""Marketing Autopilot: brands, Content Studio (local AI, batch approval), Social Publisher
(approval before publishing, simulation and a MOCK of Meta's documented Graph endpoints), Ads
Manager (financial actions need a manager, audited) and Performance Intelligence."""

from datetime import timedelta
from decimal import Decimal
from uuid import UUID

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.ai.base import LLMResult
from app.api.routes.autopilot import get_autopilot_enqueue
from app.autopilot import ai
from app.autopilot.providers import (
    MetaGraphClient,
    MetaSocialProvider,
    PostPayload,
    ProviderError,
    SimulationSocialProvider,
)
from app.autopilot.service import AutopilotService
from app.core.config import get_settings
from app.core.time import utc_now
from app.main import app
from app.models.audit_log import AuditLog
from app.models.autopilot import AdCampaign, SocialPost
from app.models.marketing import MarketingContent, MarketingPerformanceMetric
from tests.fakes import FakeLLMProvider

from .test_workspace_mfa import account, shared_workspace

API = "/api/v1/autopilot"


@pytest.fixture(autouse=True)
def settings_env(monkeypatch):
    monkeypatch.setenv("INTEGRATION_ENCRYPTION_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
    app.dependency_overrides.pop(get_autopilot_enqueue, None)


def result(model):
    return LLMResult(data=model, provider="fake", model="fake-local")


def generated(pieces):
    return result(ai.GeneratedContent(strategy_summary="Mostrar o produto", pieces=pieces))


def piece(**overrides):
    values = {
        "channel": "instagram",
        "format": "post",
        "title": "Primavera",
        "body": "Texto do post",
        "hashtags": ["primavera", "#Loja Local", ""],
        "call_to_action": "Visite a loja",
    }
    values.update(overrides)
    return ai.GeneratedPiece(**values)


def run_jobs_with(client, db_session, outcomes):
    provider = FakeLLMProvider(outcomes)

    def enqueue(job_id: str) -> None:
        AutopilotService(db_session).run_job(UUID(job_id), provider)

    app.dependency_overrides[get_autopilot_enqueue] = lambda: enqueue
    return provider


def make_brand(client, headers, name="Pixart", **extra):
    response = client.post(
        f"{API}/brands",
        headers=headers,
        json={
            "name": name,
            "tone_of_voice": "Próximo e claro",
            "target_audience": "PME em Portugal",
            "colors": ["#ff995f", "#1B1020"],
            "default_hashtags": ["pixart"],
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def team(client, db_session, slug):
    owner, _ = account(client, f"owner-{slug}@example.com")
    member, _ = account(client, f"member-{slug}@example.com")
    viewer, _ = account(client, f"viewer-{slug}@example.com")
    shared_workspace(
        client,
        db_session,
        owner,
        [
            (member, f"member-{slug}@example.com", "member"),
            (viewer, f"viewer-{slug}@example.com", "viewer"),
        ],
        slug=slug,
    )
    return owner, member, viewer


def approved_content(client, db_session, owner, brand_id):
    run_jobs_with(client, db_session, [generated([piece()])])
    job = client.post(
        f"{API}/studio/generate",
        headers=owner,
        json={"brand_id": brand_id, "brief": "Campanha de primavera para a loja"},
    ).json()
    content_id = job["result"]["content_ids"][0] if job.get("result") else None
    if content_id is None:
        job = client.get(f"{API}/jobs/{job['id']}", headers=owner).json()
        content_id = job["result"]["content_ids"][0]
    approved = client.post(
        f"{API}/studio/approvals", headers=owner, json={"content_ids": [content_id]}
    )
    assert approved.status_code == 200, approved.text
    return content_id


def test_brands_are_isolated_and_viewers_cannot_write(client, db_session) -> None:
    owner, _member, viewer = team(client, db_session, "brands")
    brand = make_brand(client, owner)
    assert brand["colors"] == ["#FF995F", "#1B1020"]
    assert brand["default_hashtags"] == ["#pixart"]

    duplicate = client.post(f"{API}/brands", headers=owner, json={"name": "pixart"})
    assert duplicate.status_code == 409
    assert client.post(f"{API}/brands", headers=viewer, json={"name": "Outra"}).status_code == 403
    bad = client.post(f"{API}/brands", headers=owner, json={"name": "X", "colors": ["red"]})
    assert bad.status_code == 422

    asset = client.post(
        f"{API}/brands/{brand['id']}/assets",
        headers=owner,
        json={"name": "Logo", "kind": "logo", "locator": "https://cdn.example.com/logo.svg"},
    )
    assert asset.status_code == 201
    detail = client.get(f"{API}/brands/{brand['id']}", headers=owner).json()
    assert detail["assets"][0]["name"] == "Logo"

    stranger, _ = account(client, "stranger-brands@example.com")
    assert client.get(f"{API}/brands/{brand['id']}", headers=stranger).status_code == 404
    assert client.get(f"{API}/brands", headers=stranger).json() == []


def test_content_studio_generates_drafts_and_batch_approval_needs_a_manager(
    client, db_session
) -> None:
    owner, member, _viewer = team(client, db_session, "studio")
    brand = make_brand(client, owner)
    provider = run_jobs_with(
        client,
        db_session,
        [
            generated(
                [
                    piece(title="Primavera — A"),
                    piece(title="Primavera — B", hashtags=["pixart"]),
                    piece(
                        title="Guia",
                        format="carousel",
                        slides=["1", "2", "3"],
                        channel="tiktok",  # not requested -> first requested channel
                    ),
                ]
            )
        ],
    )
    job = client.post(
        f"{API}/studio/generate",
        headers=member,
        json={
            "brand_id": brand["id"],
            "brief": "Campanha de primavera para a loja",
            "channels": ["instagram", "facebook"],
            "formats": ["post", "carousel"],
            "variants": 2,
        },
    )
    assert job.status_code == 202, job.text
    job = client.get(f"{API}/jobs/{job.json()['id']}", headers=member).json()
    assert job["status"] == "completed", job
    assert "Próximo e claro" in provider.calls[0]["user_prompt"]
    assert "European Portuguese" in provider.calls[0]["user_prompt"]

    content = client.get(f"{API}/studio/content?brand_id={brand['id']}", headers=member).json()
    assert len(content) == 3
    by_title = {item["title"]: item for item in content}
    assert by_title["Primavera — A"]["hashtags"] == ["#pixart", "#primavera", "#LojaLocal"]
    assert by_title["Primavera — B"]["hashtags"] == ["#pixart"]  # brand first, no duplicates
    assert by_title["Primavera — A"]["variant_group"] == by_title["Primavera — B"]["variant_group"]
    assert by_title["Guia"]["slides"] == ["1", "2", "3"]
    assert by_title["Guia"]["channel"] == "instagram"
    assert all(item["lifecycle_status"] == "draft" for item in content)

    ids = [item["id"] for item in content]
    denied = client.post(f"{API}/studio/approvals", headers=member, json={"content_ids": ids})
    assert denied.status_code == 403
    approved = client.post(f"{API}/studio/approvals", headers=owner, json={"content_ids": ids})
    assert sorted(approved.json()["approved"]) == sorted(ids)
    again = client.post(f"{API}/studio/approvals", headers=owner, json={"content_ids": ids[:1]})
    assert again.json()["skipped"][ids[0]] == "already approved"


def test_editorial_calendar_spreads_pieces_over_days(client, db_session) -> None:
    owner, _, _ = team(client, db_session, "calendar")
    brand = make_brand(client, owner)
    run_jobs_with(
        client,
        db_session,
        [generated([piece(title="Dia 1", day_offset=0), piece(title="Dia 4", day_offset=3)])],
    )
    start = (utc_now() + timedelta(days=2)).replace(microsecond=0)
    client.post(
        f"{API}/studio/generate",
        headers=owner,
        json={
            "brand_id": brand["id"],
            "brief": "Plano editorial de duas semanas",
            "mode": "editorial_calendar",
            "start_date": start.isoformat(),
        },
    )
    content = {c["title"]: c for c in client.get(f"{API}/studio/content", headers=owner).json()}
    first = content["Dia 1"]["scheduled_for"][:10]
    fourth = content["Dia 4"]["scheduled_for"][:10]
    assert first == start.date().isoformat()
    assert fourth == (start + timedelta(days=3)).date().isoformat()


def test_failed_generation_is_recorded(client, db_session) -> None:
    from app.ai.exceptions import AIProviderTimeoutError

    owner, _, _ = team(client, db_session, "failgen")
    brand = make_brand(client, owner)
    run_jobs_with(client, db_session, [AIProviderTimeoutError("The local AI timed out")])
    job = client.post(
        f"{API}/studio/generate",
        headers=owner,
        json={"brand_id": brand["id"], "brief": "Campanha de primavera para a loja"},
    ).json()
    job = client.get(f"{API}/jobs/{job['id']}", headers=owner).json()
    assert job["status"] == "failed"
    assert "timed out" in job["error"]


def test_publishing_requires_approval_then_the_scheduler_publishes(client, db_session) -> None:
    owner, member, _ = team(client, db_session, "publish")
    brand = make_brand(client, owner)
    content_id = approved_content(client, db_session, owner, brand["id"])

    denied = client.post(
        f"{API}/social/accounts",
        headers=member,
        json={
            "brand_id": brand["id"],
            "platform": "facebook",
            "display_name": "Pixart FB",
            "external_id": "1234",
        },
    )
    assert denied.status_code == 403
    facebook = client.post(
        f"{API}/social/accounts",
        headers=owner,
        json={
            "brand_id": brand["id"],
            "platform": "facebook",
            "display_name": "Pixart FB",
            "external_id": "1234",
        },
    ).json()
    instagram = client.post(
        f"{API}/social/accounts",
        headers=owner,
        json={
            "brand_id": brand["id"],
            "platform": "instagram",
            "display_name": "Pixart IG",
            "external_id": "5678",
        },
    ).json()
    meta = client.post(
        f"{API}/social/accounts",
        headers=owner,
        json={
            "brand_id": brand["id"],
            "platform": "facebook",
            "display_name": "Real",
            "external_id": "999",
            "provider": "meta",
            "access_token": "x" * 40,
        },
    )
    assert meta.status_code == 409  # Meta disabled on this installation

    when = (utc_now() + timedelta(minutes=5)).isoformat()
    no_media = client.post(
        f"{API}/social/posts",
        headers=member,
        json={
            "content_id": content_id,
            "social_account_ids": [instagram["id"]],
            "scheduled_for": when,
        },
    )
    assert no_media.status_code == 409
    queued = client.post(
        f"{API}/social/posts",
        headers=member,
        json={
            "content_id": content_id,
            "social_account_ids": [facebook["id"], instagram["id"]],
            "scheduled_for": when,
            "media_urls": ["https://cdn.example.com/primavera.jpg"],
        },
    )
    assert queued.status_code == 201, queued.text
    posts = queued.json()
    assert {p["status"] for p in posts} == {"pending_approval"}

    service = AutopilotService(db_session)
    later = utc_now() + timedelta(minutes=10)
    assert service.publish_due(later)["published"] == 0  # nothing approved yet

    ids = [p["id"] for p in posts]
    forbidden = client.post(
        f"{API}/social/posts/decisions",
        headers=member,
        json={"post_ids": ids, "decision": "approve"},
    )
    assert forbidden.status_code == 403
    decided = client.post(
        f"{API}/social/posts/decisions",
        headers=owner,
        json={"post_ids": ids, "decision": "approve"},
    )
    assert sorted(decided.json()["changed"]) == sorted(ids)

    assert service.publish_due(utc_now())["published"] == 0  # not due yet
    stats = service.publish_due(later)
    assert stats["published"] == 2
    published = client.get(f"{API}/social/posts?status=published", headers=owner).json()
    assert {p["permalink"].split("://")[0] for p in published} == {"simulation"}
    content = db_session.get(MarketingContent, UUID(content_id))
    assert content.lifecycle_status == "published"
    assert db_session.scalar(
        select(AuditLog).where(AuditLog.event_type == "autopilot.post_approve")
    )

    for post in db_session.scalars(select(SocialPost)):
        post.published_at = utc_now() - timedelta(hours=30)
    db_session.commit()
    assert service.collect_metrics() == 2
    assert db_session.scalar(select(MarketingPerformanceMetric.id))
    summary = client.get(f"{API}/performance?brand_id={brand['id']}", headers=owner).json()
    assert summary["simulated"] is True
    assert summary["published_posts"] == 2
    assert summary["totals"]["reach"] > 0
    assert summary["top_content"][0]["content_id"] == content_id


def test_retry_and_failure_paths(client, db_session) -> None:
    owner, _, _ = team(client, db_session, "retry")
    brand = make_brand(client, owner)
    content_id = approved_content(client, db_session, owner, brand["id"])
    account_ = client.post(
        f"{API}/social/accounts",
        headers=owner,
        json={
            "brand_id": brand["id"],
            "platform": "facebook",
            "display_name": "FB",
            "external_id": "42",
        },
    ).json()
    post = client.post(
        f"{API}/social/posts",
        headers=owner,
        json={
            "content_id": content_id,
            "social_account_ids": [account_["id"]],
            "scheduled_for": utc_now().isoformat(),
        },
    ).json()[0]
    client.post(
        f"{API}/social/posts/decisions",
        headers=owner,
        json={"post_ids": [post["id"]], "decision": "approve"},
    )
    disconnected = client.post(
        f"{API}/social/accounts/{account_['id']}/disconnect", headers=owner
    ).json()
    assert disconnected["status"] == "disconnected"
    row = db_session.get(SocialPost, UUID(post["id"]))
    assert row.status == "cancelled"


def mock_graph(seen):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path
        if path.endswith("/1234/feed"):
            return httpx.Response(200, json={"id": "1234_99"})
        if path.endswith("/5678/media"):
            return httpx.Response(200, json={"id": "container-1"})
        if path.endswith("/5678/media_publish"):
            return httpx.Response(200, json={"id": "media-7"})
        if path.endswith("/media-7"):
            return httpx.Response(200, json={"permalink": "https://instagram.com/p/abc"})
        if path.endswith("/bad/feed"):
            return httpx.Response(
                400, json={"error": {"message": "Invalid OAuth access token", "code": 190}}
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_meta_provider_follows_the_documented_graph_calls(monkeypatch) -> None:
    monkeypatch.setenv("META_INTEGRATION_ENABLED", "true")
    get_settings.cache_clear()
    seen: list[httpx.Request] = []
    provider = MetaSocialProvider(MetaGraphClient(get_settings(), mock_graph(seen)))
    fb = provider.publish(PostPayload("facebook", "1234", "Olá", ()), "token-abc")
    assert fb.external_id == "1234_99"
    assert seen[0].url.path == "/v23.0/1234/feed"
    assert b"access_token=token-abc" in seen[0].content
    ig = provider.publish(
        PostPayload("instagram", "5678", "Olá", ("https://cdn.example.com/a.jpg",)), "token-abc"
    )
    assert ig.permalink == "https://instagram.com/p/abc"
    with pytest.raises(ProviderError, match="Invalid OAuth"):
        provider.publish(PostPayload("facebook", "bad", "Olá", ()), "token-abc")
    with pytest.raises(ProviderError, match="requires at least one image"):
        provider.publish(PostPayload("instagram", "5678", "Olá", ()), "token-abc")
    with pytest.raises(ProviderError, match="requires at least one image"):
        SimulationSocialProvider().publish(PostPayload("instagram", "1", "x", ()), None)


def test_ads_need_a_manager_for_every_financial_step(client, db_session) -> None:
    owner, member, _ = team(client, db_session, "ads")
    brand = make_brand(client, owner)
    draft = client.post(
        f"{API}/ads",
        headers=member,
        json={
            "brand_id": brand["id"],
            "name": "Primavera leads",
            "objective": "leads",
            "daily_budget": "20.00",
            "total_budget": "50.00",
            "audience": {"locations": ["PT"], "age_min": 25, "age_max": 55},
        },
    )
    assert draft.status_code == 201, draft.text
    ad = draft.json()
    assert ad["status"] == "draft"
    no_creative = client.post(
        f"{API}/ads/{ad['id']}/decision", headers=member, json={"action": "submit"}
    )
    assert no_creative.status_code == 409
    client.patch(
        f"{API}/ads/{ad['id']}",
        headers=member,
        json={"creatives": [{"headline": "Primavera", "primary_text": "Peça já"}]},
    )
    submitted = client.post(
        f"{API}/ads/{ad['id']}/decision", headers=member, json={"action": "submit"}
    )
    assert submitted.json()["status"] == "pending_approval"
    for action in ("approve", "activate"):
        refused = client.post(
            f"{API}/ads/{ad['id']}/decision", headers=member, json={"action": action}
        )
        assert refused.status_code in (403, 409)
    approved = client.post(
        f"{API}/ads/{ad['id']}/decision", headers=owner, json={"action": "approve"}
    ).json()
    assert approved["status"] == "approved"
    assert approved["external_id"].startswith("simcamp_")
    edit = client.patch(f"{API}/ads/{ad['id']}", headers=owner, json={"name": "x"})
    assert edit.status_code == 409  # approved proposals are frozen
    budget = client.post(
        f"{API}/ads/{ad['id']}/budget",
        headers=member,
        json={"daily_budget": "40.00", "note": "Mais alcance"},
    )
    assert budget.status_code == 403
    budget = client.post(
        f"{API}/ads/{ad['id']}/budget",
        headers=owner,
        json={"daily_budget": "40.00", "note": "Mais alcance"},
    )
    assert Decimal(budget.json()["daily_budget"]) == Decimal("40.00")
    active = client.post(
        f"{API}/ads/{ad['id']}/decision", headers=owner, json={"action": "activate"}
    ).json()
    assert active["status"] == "active"
    events = set(db_session.scalars(select(AuditLog.event_type)))
    assert {
        "autopilot.ad_approve",
        "autopilot.ad_activate",
        "autopilot.ad_budget_changed",
    } <= events

    row = db_session.get(AdCampaign, UUID(ad["id"]))
    row.approved_at = utc_now() - timedelta(days=3)  # 3 days x 40 > 50 total budget
    db_session.commit()
    AutopilotService(db_session).collect_metrics()
    db_session.refresh(row)
    assert row.spend >= Decimal("50")
    assert row.status == "paused"
    assert "total budget" in row.decision_note
    summary = client.get(f"{API}/performance?brand_id={brand['id']}", headers=owner).json()
    assert summary["totals"]["spend"] > 0
    assert any(c["kind"] == "paid" for c in summary["campaigns"])


def test_recommendations_and_report_jobs_use_measured_figures(client, db_session) -> None:
    owner, _, _ = team(client, db_session, "insights")
    brand = make_brand(client, owner)
    provider = run_jobs_with(
        client,
        db_session,
        [
            result(
                ai.Recommendations(
                    summary="Poucos dados",
                    recommendations=[
                        ai.Recommendation(
                            title="Publicar mais", detail="3 por semana", priority="high"
                        )
                    ],
                )
            ),
            result(ai.ReportNarrative(executive_summary="Resumo", next_steps=["Publicar"])),
        ],
    )
    rec = client.post(
        f"{API}/performance/recommendations", headers=owner, json={"brand_id": brand["id"]}
    ).json()
    rec = client.get(f"{API}/jobs/{rec['id']}", headers=owner).json()
    assert rec["status"] == "completed"
    assert rec["result"]["recommendations"][0]["title"] == "Publicar mais"
    assert "<results>" in provider.calls[0]["user_prompt"]
    report = client.post(f"{API}/reports", headers=owner, json={"brand_id": brand["id"]}).json()
    report = client.get(f"{API}/jobs/{report['id']}", headers=owner).json()
    assert report["result"]["narrative"]["executive_summary"] == "Resumo"
    assert report["result"]["figures"]["totals"]["reach"] == 0
