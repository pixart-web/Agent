# Kiko for macOS 0.4.1 — release candidate notes

**Status:** release candidate for **owner review** (internal, unsigned).
**Built:** 2026-11-28, branch `release/kiko-0.4.1-final` (main at `7d52b3d`).

## Changes since 0.4.0

No new features: the app's interface is rebuilt on the updated toolchain, plus one fix.

- Fixed: the app could open on the sign-in screen after a restart. A session renewal asked
  by the interface and one started by the app could run at once; the server took that as a
  reused token and ended the session. Renewals now run one at a time.
- Next.js 16 (was 15) and ESLint 9; four React hook issues fixed without behaviour change.
- Node.js 26 LTS and Python 3.15 for the server images and CI.

Cold start on this Mac (`kiko-local.sh startup 5`, signed out): window 152 ms, first page
262 ms, first usable screen 281 ms (median; p95 345 ms), on par with 0.4.0 (294 ms). The
desktop journey passes on this build's code (9 launches, 43 steps).

## Artifact

|          |                                                                                        |
| -------- | -------------------------------------------------------------------------------------- |
| File     | `Kiko_0.4.1_aarch64.dmg` (5,338,225 bytes)                                             |
| SHA-256  | `d9e7c910ec2d6a0f77f1c7b5b2175cc47e9b9ebd9a5e70b15b3d777ee3d46cf7`                     |
| Requires | Apple Silicon Mac, macOS 12+; 32 GB recommended when the AI model runs on the same Mac |
| Signing  | ad-hoc (hardened runtime); **not** Developer ID signed, **not** notarised              |
