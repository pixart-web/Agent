"""Mandatory two-factor authentication at workspace level (backend enforcement)."""

from datetime import timedelta
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.time import utc_now
from app.models.audit_log import AuditLog
from app.models.knowledge import Workspace, WorkspaceMember
from app.models.refresh_token import RefreshToken
from app.models.transactional_email import TransactionalEmailOutbox
from app.models.user import User
from app.security import totp
from app.security.account_tokens import decrypt_email_payload

from .test_auth import bearer, register

PASSWORD = "securePassword123"
BLOCKED = "Two-factor authentication is required by this workspace"


def account(client: TestClient, email: str) -> tuple[dict[str, str], dict[str, object]]:
    body, _ = register(client, email=email)
    return bearer(str(body["access_token"])), body["user"]


def enrol(client: TestClient, headers: dict[str, str]) -> tuple[str, list[str]]:
    secret = client.post("/api/v1/auth/mfa/setup", headers=headers).json()["secret"]
    code = totp.code_at(secret, totp.time_step(utc_now()))
    response = client.post("/api/v1/auth/mfa/enable", headers=headers, json={"code": code})
    assert response.status_code == 200, response.text
    return secret, response.json()["recovery_codes"]


def shared_workspace(
    client: TestClient,
    db_session: Session,
    owner: dict[str, str],
    members: list[tuple[dict[str, str], str, str]],
    slug: str = "acme-security",
) -> str:
    created = client.post(
        "/api/v1/knowledge/workspaces", headers=owner, json={"name": "Acme", "slug": slug}
    )
    assert created.status_code == 201, created.text
    workspace_id = created.json()["id"]
    for headers, email, role in members:
        invited = client.post(
            f"/api/v1/workspaces/{workspace_id}/invitations",
            headers=owner,
            json={"email": email, "role": role},
        )
        assert invited.status_code == 201, invited.text
        outbox = db_session.scalar(
            select(TransactionalEmailOutbox)
            .where(TransactionalEmailOutbox.template == "workspace_invitation")
            .order_by(TransactionalEmailOutbox.created_at.desc())
        )
        token = decrypt_email_payload(outbox.encrypted_payload, get_settings().auth_secret_key)[
            "token"
        ]
        accepted = client.post(
            "/api/v1/workspaces/invitations/accept", headers=headers, json={"token": token}
        )
        assert accepted.status_code == 200, accepted.text
    for headers in [owner] + [item[0] for item in members]:
        switched = client.post(
            "/api/v1/workspaces/switch", headers=headers, json={"workspace_id": workspace_id}
        )
        assert switched.status_code == 204, switched.text
    return workspace_id


def require(client, headers, grace_days=0):
    return client.put(
        "/api/v1/workspaces/security/policy",
        headers=headers,
        json={"mfa_required": True, "mfa_grace_days": grace_days},
    )


def test_policy_needs_an_administrator_who_uses_two_factor(client, db_session) -> None:
    owner, _ = account(client, "owner@example.com")
    member, _ = account(client, "member@example.com")
    shared_workspace(client, db_session, owner, [(member, "member@example.com", "member")])

    assert require(client, member).status_code == 403
    refused = require(client, owner)
    assert refused.status_code == 409
    assert "before requiring it" in refused.json()["detail"]

    enrol(client, owner)
    enabled = require(client, owner, grace_days=7)
    assert enabled.status_code == 200, enabled.text
    body = enabled.json()
    assert body["mfa_required"] is True and body["can_manage"] is True
    assert body["compliant_members"] == 1 and body["total_members"] == 2
    statuses = {item["email"]: item["status"] for item in body["members"]}
    assert statuses == {"owner@example.com": "compliant", "member@example.com": "grace"}
    assert db_session.scalar(
        select(AuditLog).where(AuditLog.event_type == "workspace.mfa_policy_changed")
    )


def test_grace_period_then_backend_enforcement_with_allowed_paths(client, db_session) -> None:
    owner, _ = account(client, "owner@example.com")
    member, _ = account(client, "member@example.com")
    shared_workspace(client, db_session, owner, [(member, "member@example.com", "member")])
    enrol(client, owner)

    # Seven days of grace: the member keeps working and sees a deadline.
    assert require(client, owner, grace_days=7).status_code == 200
    assert client.get("/api/v1/commands", headers=member).status_code == 200
    mine = client.get("/api/v1/workspaces/security/status", headers=member).json()
    assert mine["my_status"] == "grace" and mine["my_deadline"]
    assert mine["members"] is None  # only administrators see the member list

    # Grace over (existing session, token issued before the change): blocked on the API.
    assert require(client, owner, grace_days=0).status_code == 200
    blocked = client.get("/api/v1/commands", headers=member)
    assert blocked.status_code == 403
    assert blocked.json()["detail"] == BLOCKED
    assert blocked.headers["X-Kiko-MFA-Required"] == "1"
    for method, path in [
        ("post", "/api/v1/commands"),
        ("get", "/api/v1/projects"),
        ("get", "/api/v1/workspaces/settings"),
        ("get", "/api/v1/workspaces/security/events"),
    ]:
        response = (
            client.post(path, headers=member, json={"input": "x"})
            if method == "post"
            else client.get(path, headers=member)
        )
        assert response.status_code == 403, (path, response.text)
    # Still allowed: own account, enrolment, security status, workspace list and switching.
    assert client.get("/api/v1/auth/me", headers=member).status_code == 200
    assert client.get("/api/v1/workspaces/security/status", headers=member).status_code == 200
    assert client.get("/api/v1/knowledge/workspaces", headers=member).status_code == 200

    enrol(client, member)
    assert client.get("/api/v1/commands", headers=member).status_code == 200
    # The owner's own work is never blocked.
    assert client.get("/api/v1/commands", headers=owner).status_code == 200


def test_multiple_workspaces_follow_the_active_one(client, db_session) -> None:
    owner, _ = account(client, "owner@example.com")
    member, member_user = account(client, "member@example.com")
    workspace_id = shared_workspace(
        client, db_session, owner, [(member, "member@example.com", "member")]
    )
    enrol(client, owner)
    require(client, owner, grace_days=0)
    assert client.get("/api/v1/commands", headers=member).status_code == 403

    personal = db_session.scalar(
        select(WorkspaceMember.workspace_id).where(
            WorkspaceMember.user_id == UUID(str(member_user["id"])),
            WorkspaceMember.workspace_id != UUID(workspace_id),
        )
    )
    switched = client.post(
        "/api/v1/workspaces/switch", headers=member, json={"workspace_id": str(personal)}
    )
    assert switched.status_code == 204
    assert client.get("/api/v1/commands", headers=member).status_code == 200
    client.post("/api/v1/workspaces/switch", headers=member, json={"workspace_id": workspace_id})
    assert client.get("/api/v1/commands", headers=member).status_code == 403


def test_new_members_get_their_own_grace_period(client, db_session) -> None:
    owner, _ = account(client, "owner@example.com")
    early, _ = account(client, "early@example.com")
    workspace_id = shared_workspace(
        client, db_session, owner, [(early, "early@example.com", "member")]
    )
    enrol(client, owner)
    require(client, owner, grace_days=3)
    # Pretend the policy has been on for ten days: the early member is past the deadline.
    workspace = db_session.get(Workspace, UUID(workspace_id))
    workspace.mfa_required_since = utc_now() - timedelta(days=10)
    early_member = db_session.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace.id,
            WorkspaceMember.role == "member",
        )
    )
    early_member.created_at = utc_now() - timedelta(days=20)
    db_session.commit()
    assert client.get("/api/v1/commands", headers=early).status_code == 403

    late, _ = account(client, "late@example.com")
    invited = client.post(
        f"/api/v1/workspaces/{workspace_id}/invitations",
        headers=owner,
        json={"email": "late@example.com", "role": "member"},
    )
    assert invited.status_code == 201
    outbox = db_session.scalar(
        select(TransactionalEmailOutbox)
        .where(TransactionalEmailOutbox.template == "workspace_invitation")
        .order_by(TransactionalEmailOutbox.created_at.desc())
    )
    token = decrypt_email_payload(outbox.encrypted_payload, get_settings().auth_secret_key)["token"]
    # Accepting an invitation is allowed even while a policy applies.
    assert (
        client.post(
            "/api/v1/workspaces/invitations/accept", headers=late, json={"token": token}
        ).status_code
        == 200
    )
    client.post("/api/v1/workspaces/switch", headers=late, json={"workspace_id": workspace_id})
    status = client.get("/api/v1/workspaces/security/status", headers=late).json()
    assert status["my_status"] == "grace"
    assert client.get("/api/v1/commands", headers=late).status_code == 200


def test_members_cannot_disable_two_factor_while_required(client, db_session) -> None:
    owner, _ = account(client, "owner@example.com")
    shared_workspace(client, db_session, owner, [])
    _secret, codes = enrol(client, owner)
    require(client, owner, grace_days=7)
    refused = client.post(
        "/api/v1/auth/mfa/disable",
        headers=owner,
        json={"password": PASSWORD, "code": codes[0]},
    )
    assert refused.status_code == 409
    assert "one of your workspaces" in refused.json()["detail"]
    # The refused attempt did not consume the recovery code.
    remaining = client.get("/api/v1/auth/mfa", headers=owner).json()["recovery_codes_remaining"]
    assert remaining == 10


def test_member_recovery_by_an_administrator(client, db_session) -> None:
    owner, owner_user = account(client, "owner@example.com")
    admin, _ = account(client, "admin@example.com")
    member, member_user = account(client, "member@example.com")
    outsider, _ = account(client, "outsider@example.com")
    workspace_id = shared_workspace(
        client,
        db_session,
        owner,
        [(admin, "admin@example.com", "admin"), (member, "member@example.com", "member")],
    )
    enrol(client, owner)
    enrol(client, admin)
    enrol(client, member)
    members = {
        item["email"]: item["member_id"]
        for item in require(client, owner, grace_days=0).json()["members"]
    }

    def reset(headers, email, workspace=workspace_id):
        return client.post(
            f"/api/v1/workspaces/{workspace}/members/{members[email]}/mfa-reset",
            headers=headers,
        )

    assert reset(member, "owner@example.com").status_code == 403  # members cannot
    assert reset(admin, "owner@example.com").status_code == 403  # nobody resets the owner
    assert reset(owner, "owner@example.com").status_code == 409  # own account: recovery codes
    assert reset(outsider, "member@example.com").status_code == 404  # other tenants: hidden
    own_workspace = owner_user["active_workspace_id"]
    assert reset(owner, "member@example.com", own_workspace).status_code == 404

    sessions_before = db_session.scalars(
        select(RefreshToken).where(
            RefreshToken.user_id == UUID(str(member_user["id"])),
            RefreshToken.revoked_at.is_(None),
        )
    ).all()
    assert sessions_before
    assert reset(admin, "member@example.com").status_code == 204
    target = db_session.get(User, UUID(str(member_user["id"])))
    db_session.refresh(target)
    assert target.mfa_enabled is False
    assert all(
        token.revoked_at is not None
        for token in db_session.scalars(
            select(RefreshToken).where(RefreshToken.user_id == target.id)
        )
    )
    # Blocked again until re-enrolled (grace 0).
    assert client.get("/api/v1/commands", headers=member).status_code == 403
    assert reset(admin, "member@example.com").status_code == 409  # nothing left to reset

    events = client.get("/api/v1/workspaces/security/events", headers=owner)
    assert events.status_code == 200
    kinds = [event["event_type"] for event in events.json()]
    assert "workspace.member_mfa_reset" in kinds
    assert "workspace.mfa_policy_changed" in kinds
    assert "auth.mfa_enabled" in kinds
    reset_event = next(e for e in events.json() if e["event_type"] == "workspace.member_mfa_reset")
    assert reset_event["actor_email"] == "admin@example.com"
    assert reset_event["target_email"] == "member@example.com"
    assert client.get("/api/v1/workspaces/security/events", headers=member).status_code == 403


def test_administrators_of_other_shared_workspaces_need_a_platform_admin(
    client, db_session
) -> None:
    owner, _ = account(client, "owner@example.com")
    member, _ = account(client, "member@example.com")
    friend, _ = account(client, "friend@example.com")
    workspace_id = shared_workspace(
        client, db_session, owner, [(member, "member@example.com", "member")]
    )
    # The member owns another workspace with a colleague in it.
    shared_workspace(
        client, db_session, member, [(friend, "friend@example.com", "member")], slug="other"
    )
    client.post("/api/v1/workspaces/switch", headers=owner, json={"workspace_id": workspace_id})
    client.post("/api/v1/workspaces/switch", headers=member, json={"workspace_id": workspace_id})
    enrol(client, owner)
    enrol(client, member)
    members = {
        item["email"]: item["member_id"]
        for item in require(client, owner, grace_days=7).json()["members"]
    }
    refused = client.post(
        f"/api/v1/workspaces/{workspace_id}/members/{members['member@example.com']}/mfa-reset",
        headers=owner,
    )
    assert refused.status_code == 409
    assert "platform administrator" in refused.json()["detail"]


def test_platform_admin_recovery_is_audited(client, db_session) -> None:
    operator, _ = account(client, "operator@example.com")
    locked, locked_user = account(client, "locked@example.com")
    enrol(client, locked)
    user = db_session.scalar(select(User).where(User.email == "operator@example.com"))
    user.is_superuser = True
    db_session.commit()
    path = f"/api/v1/platform-admin/users/{locked_user['id']}/mfa-reset"
    assert client.post(path, headers=locked).status_code == 403
    assert client.post(path, headers=operator).status_code == 204
    assert client.post(path, headers=operator).status_code == 409
    assert db_session.scalar(
        select(AuditLog).where(AuditLog.event_type == "auth.mfa_reset_by_platform_admin")
    )
