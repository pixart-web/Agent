# Kiko — Workspace two-factor policy

Status: implemented in 0.5.0. Builds on the per-account TOTP of 0.4.0
([authentication.md](../authentication.md#two-factor-authentication-totp)), which is unchanged:
existing enrolments, secrets and recovery codes keep working.

## What an administrator can do

In **Definições → Segurança do workspace** an owner or administrator can:

| Action                        | Detail                                                                                                       |
| ----------------------------- | ------------------------------------------------------------------------------------------------------------ |
| Require two-factor            | `PUT /api/v1/workspaces/security/policy` `{mfa_required, mfa_grace_days}`; grace 0–30 days (default 7)       |
| Inspect compliance            | `GET /api/v1/workspaces/security/status`: counts and, for administrators, every member's status and deadline |
| Identify who has not enrolled | Status per member: `compliant`, `grace` (with deadline) or `blocked`                                         |
| Recover a member              | `POST /api/v1/workspaces/{id}/members/{member_id}/mfa-reset`                                                 |
| Review security events        | `GET /api/v1/workspaces/security/events`: policy changes, resets, enrolments, recovery codes used            |

Members see only their own status. Every policy change and recovery is written to the audit log
(`workspace.mfa_policy_changed`, `workspace.member_mfa_reset`, `auth.mfa_enabled`,
`auth.mfa_disabled`, `auth.mfa_recovery_codes_regenerated`, `auth.mfa_recovery_code_used`,
`auth.mfa_reset_by_platform_admin`).

## Enforcement (backend)

The check lives in the authentication dependency (`get_current_active_user`), so it applies to
every authenticated API route, including the router-level write guard. It is evaluated on each
request; there is no cached flag in the session.

- A member's **deadline** is `max(policy switched on, member joined) + grace days`. New members
  invited after the policy get their own grace period.
- After the deadline, a member without two-factor gets `403` with
  `"Two-factor authentication is required by this workspace"` (and header
  `X-Kiko-MFA-Required: 1`) for any route **while that workspace is active**.
- Still allowed while blocked: `/api/v1/auth/*` (sign-in, enrolment, sessions, sign-out),
  `GET /api/v1/workspaces/security/status`, `POST /api/v1/workspaces/switch`,
  `POST /api/v1/workspaces/invitations/accept`, `GET /api/v1/knowledge/workspaces` (switcher
  list), `/health`, `/ready`.
- **Existing sessions**: covered immediately, because the check runs per request. Access tokens
  issued before the policy change are refused on the next call.
- **Several workspaces**: the policy of the **active** workspace applies. A blocked member can
  switch to a workspace without the policy and work there; switching back blocks again.

## Lock-out and escalation safeguards

- Only `owner`/`admin` change the policy; members, managers and viewers get `403`.
- An administrator can only **require** two-factor if they already use it (`409` otherwise), so
  the policy never locks out the person who switched it on. The owner is never blocked by a
  policy they could not satisfy.
- A user cannot **disable** two-factor while any of their workspaces requires it (`409`); the
  refused attempt does not consume the recovery code.
- **Member recovery** by a workspace administrator:
  - not for the owner, not for one's own account (use recovery codes), not between admins
    (owner authority required);
  - not for someone who administers **another shared workspace** — that recovery is for a
    platform administrator, so one tenant's admin cannot weaken another tenant's administrator;
  - other workspaces are hidden (`404`);
  - the reset clears the secret and recovery codes and **revokes all the member's sessions**;
    with a strict policy the member must enrol again before working.
- **Platform recovery**: `POST /api/v1/platform-admin/users/{id}/mfa-reset` (superuser only,
  audited), after verifying the person's identity out of band.

## Secrets

TOTP secrets stay encrypted with the auth key (Fernet); recovery codes are SHA-256 hashes,
removed when used; the last accepted time step prevents code replay (unchanged from 0.4.0).

## User experience

- During the grace period a notice under the navigation shows the deadline and "Ativar agora".
- When the API blocks a request, the web and macOS apps send the person to
  **Definições** with an explanation, scroll to "Verificação em dois passos" and hide the errors
  that only the block caused.
- Enrolment uses the QR code or manual key and shows ten recovery codes once (0.4.0 flow).

## Tests

- `apps/api/tests/test_workspace_mfa.py`: administrators vs members, grace then enforcement on
  real routes (reads and writes), allowed paths, existing sessions, several workspaces, new
  invitations, disable refused while required, member recovery (permissions, cross-tenant 404,
  owner protection, sessions revoked, audit), cross-workspace administrator rule, platform
  recovery.
- `apps/web/tests/auth-client.test.ts`: the blocked response raises the redirect event.
- Desktop journey (`apps/desktop/e2e`): enrol, require two-factor for the workspace, see
  compliance, sign in with the second factor, disable refused while required, policy off then
  disable.
- Checked by hand in the local browser with the acceptance accounts (owner + member): member
  blocked and redirected, enrols, regains access, cannot disable; owner sees compliance 2/5,
  statuses, reset action and events. Accounts were restored afterwards.
