"""Desktop update channel: manifest from a local file, version comparison, safe links."""

import json

from app.core.config import get_settings
from tests.test_marketing_autopilot import team

V1 = "/api/v1"


def test_update_channel(client, db_session, monkeypatch, tmp_path) -> None:
    owner, _member, viewer = team(client, db_session, "updates")
    monkeypatch.setenv("DESKTOP_UPDATE_MANIFEST", "")
    get_settings.cache_clear()
    off = client.get(f"{V1}/desktop/update?current=0.6.0", headers=viewer).json()
    assert off == {"configured": False, "available": False, "current": "0.6.0"}

    manifest = tmp_path / "latest.json"
    manifest.write_text(
        json.dumps(
            {
                "version": "0.7.1",
                "notes": "Correções",
                "url": "https://downloads.pixart.pt/Kiko.dmg",
            }
        )
    )
    monkeypatch.setenv("DESKTOP_UPDATE_MANIFEST", str(manifest))
    get_settings.cache_clear()
    newer = client.get(f"{V1}/desktop/update?current=0.7.0", headers=owner).json()
    assert newer["available"] is True and newer["latest"] == "0.7.1"
    assert newer["download_url"] == "https://downloads.pixart.pt/Kiko.dmg"
    same = client.get(f"{V1}/desktop/update?current=0.7.1", headers=owner).json()
    assert same["available"] is False

    manifest.write_text(json.dumps({"version": "0.8.0", "url": "javascript:alert(1)"}))
    unsafe = client.get(f"{V1}/desktop/update?current=0.7.0", headers=owner).json()
    assert unsafe["available"] is True and unsafe["download_url"] is None
    manifest.write_text("{not json")
    broken = client.get(f"{V1}/desktop/update?current=0.7.0", headers=owner).json()
    assert broken["error"] is True and broken["available"] is False
    get_settings.cache_clear()
