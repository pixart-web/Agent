"""Desktop update channel. The Kiko server tells desktop apps whether a newer build exists;
the app never installs anything by itself — the person downloads and installs the DMG."""

import json
import re
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, Query

from app.api.dependencies.auth import get_current_active_user
from app.core.config import Settings, get_settings
from app.models.user import User

router = APIRouter(prefix="/desktop", tags=["desktop-updates"])
VERSION = re.compile(r"^\d+\.\d+\.\d+$")


def _parse(version: str) -> tuple[int, int, int] | None:
    if not VERSION.match(version or ""):
        return None
    major, minor, patch = (int(part) for part in version.split("."))
    return major, minor, patch


def _safe_download(url: object) -> str | None:
    if not isinstance(url, str):
        return None
    # The desktop app only opens https links in the browser.
    parsed = urlparse(url)
    return url if parsed.scheme == "https" and parsed.hostname else None


def read_manifest(source: str, transport: httpx.BaseTransport | None = None) -> dict | None:
    if not source:
        return None
    if source.startswith("https://"):
        with httpx.Client(timeout=10, transport=transport, follow_redirects=False) as client:
            response = client.get(source)
            response.raise_for_status()
            return response.json()
    path = Path(source).expanduser()
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


@router.get("/update")
def check_update(
    _user: Annotated[User, Depends(get_current_active_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    current: Annotated[str, Query(max_length=32)],
) -> dict[str, object]:
    if not settings.desktop_update_manifest:
        return {"configured": False, "available": False, "current": current}
    try:
        manifest = read_manifest(settings.desktop_update_manifest) or {}
    except (OSError, ValueError, httpx.HTTPError):
        return {"configured": True, "available": False, "current": current, "error": True}
    latest = str(manifest.get("version", ""))
    newer = (_parse(latest) or (0, 0, 0)) > (_parse(current) or (0, 0, 0))
    return {
        "configured": True,
        "available": bool(newer and _parse(current)),
        "current": current,
        "latest": latest or None,
        "notes": str(manifest.get("notes", ""))[:4_000],
        "download_url": _safe_download(manifest.get("url")),
    }
