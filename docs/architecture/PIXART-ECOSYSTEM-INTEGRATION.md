# Pixart ecosystem integration

Status (0.5.0): Kiko has the registry, workspace connections, a resilient connector client, a
read-only **Nodera** connector and a signed event inbox. **No product is connected for real**:
the Nodera connector is validated only against a mock built from Nodera's published OpenAPI.
The other products have no service API that Kiko can use yet; their required endpoints are
specified below. Supersedes the design-only sections of
[KIKO-PIXART-ECOSYSTEM.md](../desktop/KIKO-PIXART-ECOSYSTEM.md).

## 1. Principles

1. Every product stays independently deployable and fully usable without Kiko.
2. Products integrate through documented, versioned APIs and signed events. No shared
   databases, knowledge indexes or conversation histories.
3. Kiko acts with a **service identity issued by the product**, with only the scopes it needs.
   Connecting Nodera never gives Kiko infrastructure control; CyberAudit actions stay inside the
   targets and permissions the customer authorised in CyberAudit.
4. Every write into another product is a governed Kiko action (risk level, approval,
   idempotency key, audit) executed by the backend, never by a desktop client.
5. Nothing simulated is shown as connected.

## 2. Product readiness (evidence from each repository, read-only)

| Product          | Service API today                                                                                                                                                                         | Kiko connector                                         | Status                 |
| ---------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------ | ---------------------- |
| Nodera           | Yes. OpenAPI "Nodera Core API" 0.1.0 (`api/openapi/openapi.json`); bearer **API tokens bound to one organisation with fixed scopes**, service accounts, `/health`, `/api/v1/applications` | **Read-only** (`applications.read`): health, list apps | Mock-tested only       |
| CyberAudit       | User JWT + RBAC per organisation (`docs/development/api.md`); OpenAPI at `/docs`; no service-account/API-token model found                                                                | none                                                   | Needs service identity |
| SearchAnvil      | Session cookie + CSRF only (`docs/API.md`); no token auth                                                                                                                                 | none                                                   | Needs service API      |
| Web Content Flow | Internal contracts (`architecture/contracts/*`); no external service API documented                                                                                                       | none                                                   | Needs service API      |

"Mock-tested" means the connector passes contract tests against an isolated mock that returns
the documented shapes (`apps/api/tests/test_pixart_connections.py`). It has not talked to a
real Nodera; that needs an authorised Nodera test environment and a service token.

## 3. What Kiko implements

| Area                  | Implementation                                                                                                                                                                                    |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Registry              | `pixart_applications` (platform admin): address, API version, docs, status; `available` only with a recorded contract                                                                             |
| Connections           | `pixart_app_connections`: one per (workspace, product); owner/admin only; scopes ⊆ the connector's needs; credential + webhook secret encrypted with `INTEGRATION_ENCRYPTION_KEY`, never returned |
| Tenant isolation      | Connections of other workspaces are `404`; events are bound to one connection                                                                                                                     |
| Outbound calls        | Off unless `PIXART_CONNECTORS_ENABLED=true`; HTTPS only, private hosts refused (unless `PIXART_APPS_ALLOW_PRIVATE_HOSTS` for local tests); 5 s timeout; no redirects                              |
| Retries / idempotency | GET retried twice with backoff; writes never retried blindly and always carry `Idempotency-Key`; every call carries `X-Request-ID`                                                                |
| Circuit breaker       | Per product address: opens after 3 failed calls, 60 s, then half-open                                                                                                                             |
| Credential rotation   | `POST /api/v1/pixart-apps/connections/{id}/rotate` replaces the token and always the webhook secret (old secret stops working at once); audited                                                   |
| Inbound events        | `POST /api/v1/pixart-events/{connection_id}`: HMAC-SHA256, 5-minute replay window, stored once per event id (idempotent), 64 KB limit; `202`, duplicate reported                                  |
| Audit                 | `pixart.connection_created`, `pixart.connection_rotated`, `pixart.connection_deleted`, platform registry changes                                                                                  |
| Interface             | Integrações → "Produtos Pixart" (registry) and "Ligações deste workspace": real status, authorised actions, last error, events; admins check, rotate, remove                                      |

## 4. The contract every product should expose: `pixart-integration/1`

Products keep their own APIs; this is the minimum surface Kiko needs, versioned independently.

### 4.1 Discovery and health

`GET /.well-known/pixart-integration` (public, cacheable):

```json
{
  "product": "cyberaudit",
  "contract": "pixart-integration/1",
  "contract_versions": ["1"],
  "api_base": "https://cyberaudit.example.com/integration/v1",
  "auth": {
    "type": "bearer",
    "token_endpoint": "/api/v1/service-accounts/{id}/tokens"
  },
  "events": { "signature": "hmac-sha256", "header": "X-Pixart-Signature" },
  "capabilities": [
    {
      "key": "cyberaudit.findings.list",
      "scope": "findings.read",
      "writes": false,
      "requires_approval": false
    },
    {
      "key": "cyberaudit.scan.request",
      "scope": "scans.request",
      "writes": true,
      "requires_approval": true,
      "limits": "authorised targets only"
    }
  ]
}
```

`GET /health` → `200 {"status":"ok"}` (no secrets, no auth).

### 4.2 Authentication and authorisation

- **Service accounts** per customer organisation, created by an organisation admin in the
  product, issuing **bearer tokens with fixed scopes**, an expiry and rotation (Nodera already
  does this).
- The token is bound to one organisation; requests for any other organisation are refused.
- Scopes are the product's own permissions; Kiko requests the smallest set per capability.

### 4.3 Tasks (writes)

`POST /integration/v1/tasks` with `Idempotency-Key` (required) and `X-Request-ID`:

```json
{
  "capability": "cyberaudit.scan.request",
  "input": { "target_id": "c5b1…", "profile": "baseline" },
  "requested_by": {
    "system": "kiko",
    "approval_id": "a8f2…",
    "user_display": "Ana (owner)"
  },
  "callback": { "events": true }
}
```

→ `202 {"task_id": "...", "status": "queued"}`. Same key + same body ⇒ same task; same key +
different body ⇒ `409`. The product re-checks scope, target authorisation and its own approval
rules; `requires_approval` capabilities must reference the Kiko approval that authorised them.

`GET /integration/v1/tasks/{id}` → `{"status": "queued|running|succeeded|failed|cancelled",
"result": {...}, "error": {"code": "...", "message": "..."}}`.

### 4.4 Events (product → Kiko)

`POST {kiko}/api/v1/pixart-events/{connection_id}` with headers
`X-Pixart-Timestamp: <unix seconds>` and
`X-Pixart-Signature: sha256=<hex HMAC-SHA256(secret, "<timestamp>." + body)>`:

```json
{
  "id": "evt_01JD…",
  "type": "task.succeeded",
  "occurred_at": "2026-11-29T10:00:00Z",
  "data": { "task_id": "…", "summary": "3 findings (1 high)" }
}
```

Types: `task.queued|running|succeeded|failed`, `approval.required`, `notification`,
`<product>.<resource>.<change>` (e.g. `application.status_changed`). Deliver at least once,
retry with backoff for 24 h; Kiko deduplicates by `id`.

### 4.5 Versioning

Path version (`/integration/v1`) plus `contract_versions` in the manifest. Additive changes
keep the version; breaking changes add `v2` and keep `v1` for at least one release cycle. Kiko
refuses a product whose manifest does not list a version it supports.

## 5. Acceptance tests for a product connector

1. Manifest validates against the schema above; unsupported `contract_versions` ⇒ connection
   refused.
2. Health `200`; outage ⇒ Kiko shows "Indisponível" and the breaker opens after 3 failures.
3. A token for organisation A cannot read organisation B (`403`); Kiko shows "credential
   rejected".
4. A capability outside the granted scopes is never offered or called.
5. Writes: duplicate `Idempotency-Key` returns the same task; no blind retry.
6. `requires_approval` capability without a Kiko approval id ⇒ product refuses.
7. Events: bad signature, stale timestamp, oversized body ⇒ `401`; duplicate id ⇒ not stored
   twice.
8. Credential rotation: old token and old webhook secret stop working.
9. Kiko stays fully usable with the product down; the product stays fully usable with Kiko down.

## 6. Implementation tasks per product (for each team; not done here)

- **Nodera**: provide an authorised test environment and a service token with only
  `applications.read`; optionally publish `/.well-known/pixart-integration`; add HMAC event
  delivery for application status changes.
- **CyberAudit**: service accounts with scoped tokens (`findings.read`, `scans.request` limited
  to authorised targets); `integration/v1` tasks + events; approval reference on scan requests.
- **SearchAnvil**: token authentication for service accounts (today only session + CSRF);
  read capabilities (`projects.read`, `reports.read`); events for finished audits.
- **Web Content Flow**: service API for content generation requests and results
  (`content.request` requires approval for publishing); events for finished generations.

## 7. Operational notes

- Enable in an environment only after the product contract is recorded in the registry and a
  least-privilege service token exists: `PIXART_CONNECTORS_ENABLED=true`.
- Events need the Kiko API reachable from the product over the private network; the webhook
  path carries the connection id and every request is verified by HMAC.
- Webhook secrets are shown once; store them in the product's secret store.
