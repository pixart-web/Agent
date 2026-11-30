# Kiko for macOS — Distribution

Status (0.5.0): every build so far is an **internal release candidate**: ad-hoc signed,
hardened runtime, **not Developer ID signed, not notarised**. The release script is ready to
sign and notarise as soon as the owner provides an Apple Developer account; nothing was
purchased and no signing credential was used.

## 1. What a public build needs

| Requirement                          | Status                                                                                                                                                                                                           |
| ------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Apple Developer Program              | **Owner decision** (paid yearly membership, organisation account for "Pixart")                                                                                                                                   |
| Developer ID Application certificate | Created in the account, installed in the build Mac's keychain; identity string passed as `APPLE_SIGNING_IDENTITY`                                                                                                |
| Hardened runtime                     | On (`bundle.macOS.hardenedRuntime: true`; the script signs with `--options runtime`)                                                                                                                             |
| Entitlements                         | `src-tauri/entitlements.plist`: `com.apple.security.network.client` only (no camera, microphone, files, location)                                                                                                |
| Notarisation                         | `xcrun notarytool submit --wait` with an App Store Connect API key (preferred) or Apple ID + app-specific password, then `stapler staple`; the script only reports "notarised" after `stapler validate` succeeds |
| DMG                                  | Built with `hdiutil` (UDZO), verified, signed with the same identity when available                                                                                                                              |
| Checksums                            | `Kiko_<version>_aarch64.dmg.sha256` beside the DMG; also recorded in release notes                                                                                                                               |
| Build provenance                     | `….dmg.provenance.json`: version, exact source revision, build time, toolchain versions, signing and notarisation state; the script refuses to build from a dirty tree                                           |
| Architecture                         | Apple Silicon (`aarch64`); Intel builds would need a separate target and testing                                                                                                                                 |
| Gatekeeper                           | Ad-hoc builds are blocked on other Macs (users must right-click → Open or remove the quarantine attribute); notarised builds open normally                                                                       |

## 2. Release procedure

```bash
# on the build Mac, clean checkout of the release commit
apps/desktop/scripts/release-macos.sh --out ~/Documents
# with credentials (public candidate):
APPLE_SIGNING_IDENTITY="Developer ID Application: Pixart … (TEAMID)" \
APPLE_API_KEY_PATH=~/secure/AuthKey_XXXX.p8 APPLE_API_KEY_ID=XXXX APPLE_API_ISSUER=… \
apps/desktop/scripts/release-macos.sh --out ~/Documents
```

Then: run the desktop journey on the built code, install on a clean Mac, attach the DMG,
`.sha256` and `.provenance.json` to the (private) release, and update the release notes.

## 3. Updates (future)

Tauri's updater plugin can deliver signed updates: an update manifest (version, notes, URL,
signature) served over HTTPS from Pixart infrastructure, signed with a separate updater key
(kept offline), verified by the app before installing. Not enabled yet; it needs the update
server, the key custody decision and a notarised build pipeline first. Until then, updates are
manual DMG installs.

## 4. What an internal build is good for

Owner testing on Macs where the user can approve an unsigned app. It must not be published or
sent to customers.
