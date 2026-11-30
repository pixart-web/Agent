# Kiko — External business integrations review (0.5.0)

Business integrations (mail, calendar, code hosting, billing) are separate from AI inference.
They may be enabled only with explicit authorisation; **external AI inference stays prohibited**
(Codex is refused in production because it runs inference on an external service). No real
credential was used, no email sent, no repository changed and no billing transaction created
during this review.

| Integration          | Default                   | Scopes / permissions                                                                                                                                            | Approval boundary                                                                                      | Token storage                                                     | Rotation                                                            | Failure / disabled behaviour                                                                         | Launch                                                              |
| -------------------- | ------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------- | ------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------- |
| Gmail                | off                       | `gmail.readonly`; `gmail.send` only with `EMAIL_SEND_ENABLED`; `gmail.modify` only with `EMAIL_MARK_READ_ENABLED`; account allowlist required                   | `email.send` / write tools are **yellow** (human approval with exact payload review); sales agent only | OAuth tokens encrypted with `INTEGRATION_ENCRYPTION_KEY` (Fernet) | Reconnect replaces tokens; rotate the Fernet key with re-encryption | Disabled: tools not offered to agents (0.5.0) and refused at execution; API reports "not configured" | Optional (can stay disabled)                                        |
| Google Calendar      | off                       | `calendar.readonly`; `calendar.events` only with `CALENDAR_WRITE_ENABLED`; account allowlist required                                                           | create/update/cancel event are **yellow**                                                              | as Gmail                                                          | as Gmail                                                            | as Gmail                                                                                             | Optional                                                            |
| SMTP (transactional) | off                       | One sending account (verification, reset, invitations)                                                                                                          | System emails only, no agent access                                                                    | `SMTP_PASSWORD` secret                                            | Rotate at the provider and in the secret file                       | Queued in the transactional outbox; retried; failures visible in logs/metrics                        | **Required** when email verification is on (production requires it) |
| GitHub               | off                       | Fine-grained token; **repository allowlist now has no default** (0.5.0: empty; production refuses to start with GitHub on and no list); branch prefix allowlist | create issue/branch/PR/comment are **yellow**; merges are not offered                                  | Token in the worker environment only                              | Rotate at GitHub, update the secret                                 | Disabled: tools hidden from agents and refused                                                       | Optional                                                            |
| Codex                | off                       | n/a                                                                                                                                                             | n/a                                                                                                    | n/a                                                               | n/a                                                                 | **Refused in production** (external AI); the CLI is not in the image                                 | Excluded                                                            |
| Billing              | `DisabledBillingProvider` | none                                                                                                                                                            | Plan changes are owner actions; no automatic charges                                                   | none                                                              | n/a                                                                 | Fails closed: "Billing provider is not configured"; trials/entitlements still enforced               | Owner decision (provider not chosen)                                |

## Changes made in this review

- `GITHUB_ALLOWED_REPOSITORIES` and `CODEX_ALLOWED_REPOSITORIES` no longer default to
  `pixart-web/Agent`. Enabling GitHub without choosing repositories now fails at start-up
  instead of silently allowing writes (with approval) to a real repository.
- Agents are no longer offered tools of disabled integrations (they would only fail).

## Verification

- Least-privilege scopes: `app/integrations/email/oauth.py`, `app/integrations/calendar/oauth.py`.
- Approval levels: `app/execution/tools/{email,calendar,github}.py` (`RiskLevel.YELLOW` for
  writes); approval and fingerprint enforcement are covered by `test_execution_engine.py`.
- Disabled-state and configuration checks: `test_email_integration.py`,
  `test_calendar_integration.py`, `test_github_integration.py`, `test_observability.py`
  (production configuration rules).
- Real-provider journeys remain untested by design (`docs/operations/google-integration-validation.md`
  describes the authorised test-account procedure).

## Required for launch

Only **SMTP** (or another transactional mail relay) is required, because production requires
email verification. Gmail, Calendar, GitHub and billing can launch disabled.
