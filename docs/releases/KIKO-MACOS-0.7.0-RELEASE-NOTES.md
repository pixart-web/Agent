# Kiko 0.7.0 — release notes

**Status:** internal build for the owner. Ad-hoc signed, hardened runtime; **not Developer ID
signed, not notarised**. The exact revision and SHA-256 are in the provenance file beside the
DMG.

## What is new since 0.6.0

Implements the 25 proposals for an autonomous Kiko (see
`docs/product/KIKO-FEATURE-AUDIT-2026-12-04.md` for what is real, simulated or waiting on
credentials). All AI work stays on this Mac (Ollama, Gemma 4; Whisper for speech).

**Autonomy** (new "Autonomia" screen)

- Goals: the owner states an objective; the local AI plans it in steps across agents, Kiko
  checks in on progress and reviews the goal. "Começar este passo" turns a step into a command.
- Proactive cycle: every 15 minutes Kiko scans proposals waiting, idle and won opportunities,
  unanswered emails, goal steps due, failed posts, ads near budget, overdue invoices, tickets
  at risk, open incidents and late projects, and makes suggestions.
- Progressive trust: per kind of action, a policy (ask / automatic) with active hours, a daily
  limit and a maximum amount. After five accepted suggestions in a row Kiko offers to handle
  that kind alone. Red-risk actions and trust upgrades never run alone.
- Preference memory: what the team prefers (tone, clients, times) is remembered and given to
  the agents as context; editable and removable.
- Result verification: after sending an email, creating an event or opening an issue, Kiko
  reads it back with the matching read tool and records whether it is confirmed.
- Hand-offs between agents (e.g. a won opportunity becomes a project for the Projects agent).
- Timeline of everything Kiko did, in Portuguese.

**New agents and screens**

- Operations: HTTP, SSL certificate and backup-folder monitors, incidents opened and resolved
  automatically.
- Finance: invoices from accepted proposals (draft, issue, paid, cancel), expenses with
  recurrence, overdue reminders.
- Projects: time entries, weekly summary, project report by template or local AI.
- Support: tickets from email, WhatsApp, widget or manual entry, SLA by priority, AI reply
  suggestion; sending a reply still goes through approvals.

**Connectors** (new "Conectores" screen; credentials encrypted with Fernet)

- WhatsApp Business (Cloud API): inbox, replies, inbound orders become commands; local
  simulation without credentials. "Ativar número" registers the number (two-step PIN) and
  subscribes the app to the WhatsApp Business Account; `kiko-local.sh start tunnel` gives the
  webhooks a temporary public https address on this Mac.
- Portuguese certified invoicing: InvoiceXpress, Moloni, Vendus; local simulation numbering
  `KIKO-<year>/<n>` without credentials.
- WordPress / WooCommerce: posts, drafts, SEO check, orders, low stock and stock updates.
- Microsoft 365 (Outlook mail and calendar through Graph), Google Drive, OneDrive, Dropbox file
  browsing and import into the knowledge base.
- LinkedIn and TikTok publishing and Google Ads campaigns behind integration switches, same
  approval flow as Meta.
- Meetings: audio upload, local transcription (Whisper `small`), minutes and action items that
  become commands.
- OCR of documents and receipts with the local vision model.

**Ecosystem** (new "Ecossistema" screen)

- Kiko as identity provider (OpenID Connect) for Pixart apps, with consent screen.
- Platform events, rules (event → command) and signed outgoing webhooks with retries.
- Embeddable support widget per site (origin-checked public key).
- Agency: client branding and white-label reports (preview and print).

**Experience**

- Voice requests: record up to 60 s on the home screen or Autonomy, review the transcription,
  send as a request. The app asks for microphone permission.
- Phone approvals: "Decisões (telemóvel)" screen with large buttons, installable as a web app;
  red-risk approvals need an explicit confirmation.
- Update check: Settings → "Procurar atualizações" and the app menu read the configured update
  manifest and open the download (https only).
- New menu entries and ⌘9 for Autonomy.

## Migration

- Database: Alembic `20261204_0043` (additive: 29 new tables). Run `alembic upgrade head`.
- Configuration: `INTEGRATION_ENCRYPTION_KEY` is required for connectors and webhooks
  (`kiko-local.sh` creates one on first start). Optional: `AUTONOMY_AUTO_PLAN`,
  `AUTONOMY_SCAN_INTERVAL_MINUTES`, `LINKEDIN_/TIKTOK_/GOOGLE_ADS_INTEGRATION_ENABLED` and
  credentials, `MICROSOFT_*` (needs an Entra app registration), `SPEECH_MODEL`,
  `SPEECH_MODEL_DIR`, `AI_LOCAL_VISION_MODEL`, `SSO_*`, `PUBLIC_API_URL`,
  `WEBHOOK_ALLOW_PRIVATE_HOSTS` (local testing only), `DESKTOP_UPDATE_MANIFEST`.
  See `.env.example`.
- New Python dependencies: `faster-whisper`, `pypdfium2` and `pillow` (OCR of PDFs and images). The Whisper model (~480 MB) downloads once into
  `SPEECH_MODEL_DIR`.

## Known limitations

- Live connectors need real accounts and credentials; without them they run in clearly
  labelled simulation or report what is missing.
- Phone approvals need the phone to reach this Mac's web app on the network; nothing is
  exposed to the internet by default.
- There is no public update channel yet; the check reads a local manifest file.
- Not notarised: macOS warns on first open.

## Rollback

- macOS app: reinstall the 0.6.0 DMG (`~/Documents/Kiko_0.6.0_aarch64.dmg`, kept until 0.7.0
  is accepted).
- Database: `alembic downgrade 20261201_0042` drops all 0.7 data (goals, suggestions,
  connectors, invoices, tickets, meetings, events, webhooks, widgets, SSO clients).
