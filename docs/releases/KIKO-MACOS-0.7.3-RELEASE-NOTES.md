# Kiko for macOS 0.7.3

- The local services keep running when Kiko is closed. Closing the app from the Dock makes macOS
  terminate every process that belongs to it, which also stopped the services. They are now
  started by launchd (job `pt.pixart.kiko.engine`) and no longer belong to the app.
- The job is loaded when Kiko needs the services. Nothing starts at login.
- To stop the services: `scripts/local/kiko-local.sh stop`.

Includes 0.7.2: the stray orange focus bars are gone.

Ad-hoc signed, not notarised.
