# Kiko for macOS 0.7.1

Internal build: ad-hoc signature, not Developer ID signed, not notarised.

- **Opens on its own.** When the app uses the server on this Mac and it is not running (for
  example after a restart), Kiko starts the services itself and opens when they answer. No
  Terminal needed. Measured cold start of the API on the owner's Mac: about 20 seconds.
- Closing the app leaves the services running, so automations keep working.
  `scripts/local/kiko-local.sh stop` stops them.
- If the project lives on an external disk that is not connected, the app names the disk.
- The opening error screen is now fully in Portuguese and shows the actual reason.
- After a restart of the Mac, old process files can no longer make a stopped service look as if
  it were running.

How it works: `kiko-local.sh start` records its location in
`~/Library/Application Support/pt.pixart.kiko/local-engine.json`. The app only runs that
script, only with `start`, and only when the configured server is on this Mac.
macOS asks once for access to the external disk. Output goes to
`~/Library/Logs/pt.pixart.kiko/engine.log`.

Everything else is as in [0.7.0](KIKO-MACOS-0.7.0-RELEASE-NOTES.md).
