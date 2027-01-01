#!/usr/bin/env bash
# Build a Kiko for macOS release: app bundle, DMG, SHA-256 and a provenance file.
#
#   apps/desktop/scripts/release-macos.sh [--out ~/Documents]
#
# Signing: with APPLE_SIGNING_IDENTITY ("Developer ID Application: … (TEAMID)") the bundle is
# signed with hardened runtime and the entitlements; with notarisation credentials it is
# notarised and stapled:
#   APPLE_API_KEY_PATH + APPLE_API_KEY_ID + APPLE_API_ISSUER   (App Store Connect API key), or
#   APPLE_ID + APPLE_TEAM_ID + APPLE_APP_PASSWORD              (app-specific password)
# Without them the build is ad-hoc signed and every output says INTERNAL / NOT NOTARISED.
# Never claim notarisation unless `xcrun stapler validate` passed (this script checks it).
set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
OUT="$HOME/Documents"
[ "${1:-}" = "--out" ] && OUT="${2:?--out needs a directory}"
export PATH="$HOME/.rustup/toolchains/stable-aarch64-apple-darwin/bin:$PATH"

VERSION="$(node -p "require('$HERE/src-tauri/tauri.conf.json').version")"
REVISION="$(git -C "$REPO" rev-parse HEAD)"
DIRTY="$(git -C "$REPO" status --porcelain --untracked-files=no | wc -l | tr -d ' ')"
[ "$DIRTY" = "0" ] || { echo "refusing: the working tree has uncommitted changes" >&2; exit 2; }

echo "Building Kiko $VERSION from $REVISION"
(cd "$HERE" && pnpm run build:ui && CI=true pnpm exec tauri build --bundles app)
git -C "$REPO" checkout -q apps/web/next-env.d.ts 2>/dev/null || true
APP="${CARGO_TARGET_DIR:-$HERE/src-tauri/target}/release/bundle/macos/Kiko.app"

SIGNING="ad-hoc"
if [ -n "${APPLE_SIGNING_IDENTITY:-}" ]; then
  echo "Signing with Developer ID"
  codesign --force --deep --options runtime --timestamp \
    --entitlements "$HERE/src-tauri/entitlements.plist" \
    --sign "$APPLE_SIGNING_IDENTITY" "$APP"
  SIGNING="developer-id"
fi
codesign --verify --deep --strict "$APP"

STAGE="$(mktemp -d)"
ditto "$APP" "$STAGE/Kiko.app"
ln -s /Applications "$STAGE/Applications"
DMG="$OUT/Kiko_${VERSION}_aarch64.dmg"
hdiutil create -volname Kiko -srcfolder "$STAGE" -ov -format UDZO "$DMG" >/dev/null
hdiutil verify "$DMG" >/dev/null
[ "$SIGNING" = "developer-id" ] && codesign --sign "$APPLE_SIGNING_IDENTITY" --timestamp "$DMG"

NOTARISED=false
if [ "$SIGNING" = "developer-id" ]; then
  if [ -n "${APPLE_API_KEY_PATH:-}" ]; then
    xcrun notarytool submit "$DMG" --key "$APPLE_API_KEY_PATH" --key-id "$APPLE_API_KEY_ID" \
      --issuer "$APPLE_API_ISSUER" --wait
  elif [ -n "${APPLE_ID:-}" ]; then
    xcrun notarytool submit "$DMG" --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" \
      --password "$APPLE_APP_PASSWORD" --wait
  fi
  if xcrun stapler staple "$DMG" >/dev/null 2>&1 && xcrun stapler validate "$DMG" >/dev/null 2>&1; then
    NOTARISED=true
  fi
fi

SHA="$(shasum -a 256 "$DMG" | awk '{print $1}')"
echo "$SHA  $(basename "$DMG")" > "$DMG.sha256"
cat > "$DMG.provenance.json" <<JSON
{
  "product": "Kiko for macOS",
  "version": "$VERSION",
  "source_revision": "$REVISION",
  "built_at": "$(date -u +%FT%TZ)",
  "builder": {"os": "$(sw_vers -productVersion)", "arch": "$(uname -m)",
              "node": "$(node --version)", "rustc": "$(rustc --version | awk '{print $2}')",
              "tauri_cli": "$(node -p "require('$HERE/node_modules/@tauri-apps/cli/package.json').version")"},
  "artifact": {"file": "$(basename "$DMG")", "bytes": $(stat -f %z "$DMG"), "sha256": "$SHA"},
  "signing": "$SIGNING",
  "hardened_runtime": true,
  "notarised": $NOTARISED,
  "distribution": "$( [ "$NOTARISED" = true ] && echo public-candidate || echo 'INTERNAL - NOT NOTARISED' )"
}
JSON
echo "DMG:        $DMG"
echo "SHA-256:    $SHA"
echo "Signing:    $SIGNING; notarised: $NOTARISED"
[ "$NOTARISED" = true ] || echo "INTERNAL RELEASE CANDIDATE - not Developer ID signed / not notarised"

python3 -c "import json,sys; json.load(open(sys.argv[1]))" "$DMG.provenance.json" || { echo "provenance file is not valid JSON" >&2; exit 1; }
