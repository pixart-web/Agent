# Kiko 0.6.0 — release notes

**Status:** internal build for the owner. Ad-hoc signed, hardened runtime; **not Developer ID
signed, not notarised**. The exact revision and SHA-256 are in the provenance file beside the
DMG.

## What is new since 0.5.0

Closes the gaps found by the feature audit against the Kiko feature list
(`docs/product/KIKO-FEATURE-AUDIT-2026-11-30.md`).

**Marketing Autopilot** (new screen in the main navigation)

- Brand Intelligence: several brands per workspace with tone of voice, audience, products,
  goals, guidelines, colours, hashtags and an asset library; the Marketing Agent uses the
  brand profile as permanent context.
- Content Studio: the local AI writes posts, carousels, stories, reels, video scripts, ads,
  articles and emails with hashtags, a call to action, variants, image briefs and editorial
  calendars. A manager approves one by one or in a batch.
- Local images: the Studio generates images on this Mac with the local image model (FLUX.2
  Klein through Ollama). Images stay on the machine.
- Social Publisher: Facebook and Instagram accounts per brand, a publication queue, approval
  before anything is published, automatic publishing at the scheduled time, errors and retry,
  publication history and metrics.
- Ads Manager: campaign proposals (objective, audience, budget, creatives). Approval,
  activation, pausing and budget changes are reserved to owners, admins and managers and are
  audited; a campaign pauses itself at its total budget.
- Performance Intelligence: reach, impressions, engagement, clicks, conversions, spend,
  rates, campaign comparison, best content, AI recommendations and a written report.
- Without Meta credentials everything runs in a clearly labelled **local simulation**; the
  Meta Graph/Marketing API client is ready but off (`META_INTEGRATION_ENABLED`).

**Productivity and communication**

- "O seu dia" on the home screen: tasks due, reminders, commercial follow-ups, scheduled
  content, emails to answer and approvals waiting.
- Reminders with in-app notifications.
- Email triage by the local AI (summary, importance, kind of request, needs reply) and
  "Criar tarefa para o Kiko" from an email. Needs a connected email account.

**CRM**

- Proposals with status, value, follow-up date and audit; opportunity follow-ups; commercial
  report (pipeline by stage, win rate, proposal acceptance, overdue follow-ups).

**Workspaces and ecosystem**

- Teams inside a workspace.
- Kiko Embedded: connected Pixart products can send signed requests that become commands in
  the workspace (same planning, approvals and audit).

**Dependencies**

- Next.js 16.4.6, Vitest 5, qrcode-generator 2, Starlette 1.10, pypdf 7.

**Fixes**

- The restore rehearsal left its second API running after finishing.
- The Brands tab opened the "new brand" form while brands were still loading.
- Content Studio left hashtags and the call to action empty, and returned three versions of
  one idea when one variant was asked (prompt `autopilot-v2`).

## Migration

- Database: Alembic `20261130_0041` (Marketing Autopilot) and `20261201_0042` (triage,
  reminders, proposals, teams, Embedded requests). Both are additive; run
  `alembic upgrade head` before starting the new services.
- Configuration (optional): `META_INTEGRATION_ENABLED` (default off), `META_GRAPH_VERSION`,
  `META_AD_ACCOUNT_ID`, `META_ADS_ACCESS_TOKEN`, `AI_IMAGE_MODEL` (default `x/flux2-klein`),
  `MEDIA_STORAGE_DIR` (compose files mount a `media` volume).
- Local image generation needs an Ollama build with image support and the image model
  (`ollama pull x/flux2-klein`, about 6 GB). Ollama removed image generation in 0.32.6, so
  on this Mac `kiko-local.sh` runs the official Ollama 0.32.5 as a second, Kiko-only server on
  127.0.0.1:11435 (`imagegen`) reading the same model store; set `AI_IMAGE_BASE_URL` to use it.

## Rollback

- macOS app: reinstall the 0.5.0 DMG (`~/Documents/Kiko_0.5.0_aarch64.dmg`, kept until 0.6.0
  is accepted).
- Server: redeploy the previous image digests. The migrations can be downgraded
  (`alembic downgrade 20261129_0040`) only if losing brands, publications, ad proposals,
  triage, reminders, proposals and teams is acceptable.
