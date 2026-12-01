"""Local image generation for the Content Studio (Ollama image models, e.g. FLUX.2 Klein).

The model runs on the same local runtime as the text model; nothing is sent outside. Images
are stored under MEDIA_STORAGE_DIR and attached to the content as a marketing asset served by
the authenticated media endpoint. They are not public URLs, so publishing to the real Meta API
needs the image hosted somewhere public (the simulation provider accepts them as they are).
"""

import base64
import hashlib
from pathlib import Path
from uuid import UUID

import httpx

from app.autopilot.ai import brand_context
from app.core.config import Settings
from app.core.network import is_private_endpoint
from app.core.time import utc_now
from app.models.autopilot import AutopilotJob, MarketingBrand
from app.models.marketing import MarketingAsset, MarketingContent

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
SIZES = {
    "square": (1024, 1024),
    "portrait": (832, 1040),
    "story": (720, 1280),
    "landscape": (1216, 640),
}
MAX_BYTES = 20 * 1024 * 1024


class ImageGenerationError(ValueError):
    pass


def media_root(settings: Settings) -> Path:
    root = Path(settings.media_storage_dir).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    return root


def image_prompt(brief: str, brand: MarketingBrand | None) -> str:
    style = ""
    if brand is not None:
        colours = ", ".join(brand.colors)
        style = f" Brand: {brand.name}. Style consistent with: {brand.tone_of_voice[:200]}." + (
            f" Use the brand colours {colours}." if colours else ""
        )
    return (
        f"{brief.strip()}{style} Professional marketing photograph or illustration, "
        "no text, no letters, no logos, no watermarks."
    )[:1_500]


def call_image_model(
    settings: Settings, prompt: str, width: int, height: int, transport=None
) -> bytes:
    base = (settings.ai_image_base_url or settings.ai_local_base_url).rstrip("/")
    if not is_private_endpoint(base):
        raise ImageGenerationError("The image model must run on this machine or a private host")
    if not settings.ai_image_model:
        raise ImageGenerationError("Local image generation is not configured")
    try:
        with httpx.Client(timeout=settings.ai_image_timeout_seconds, transport=transport) as client:
            response = client.post(
                f"{base}/api/generate",
                json={
                    "model": settings.ai_image_model,
                    "prompt": prompt,
                    "stream": False,
                    "width": width,
                    "height": height,
                    "options": {"width": width, "height": height},
                },
            )
    except httpx.HTTPError as error:
        raise ImageGenerationError("The local image model is not reachable") from error
    if response.status_code == 404:
        raise ImageGenerationError(f"The image model {settings.ai_image_model} is not installed")
    if response.status_code >= 400:
        try:
            detail = str(response.json().get("error", ""))[:200]
        except ValueError:
            detail = ""
        if "not currently supported" in detail:
            raise ImageGenerationError(
                "The local AI runtime on this machine cannot generate images "
                "(it needs an Ollama build with image support)"
            )
        raise ImageGenerationError(
            f"The local image model failed ({response.status_code}) {detail}".strip()
        )
    body = response.json()
    encoded = body.get("image") or (body.get("images") or [None])[0]
    if not encoded:
        raise ImageGenerationError("The local model returned no image")
    data = base64.b64decode(encoded)
    if len(data) > MAX_BYTES or not data.startswith(PNG_MAGIC):
        raise ImageGenerationError("The local model returned an invalid image")
    return data


def generate_images(service, job: AutopilotJob, transport=None) -> dict[str, object]:
    """Worker side of an `image_generation` job: {content_id, prompt?, size, count}."""
    payload = job.input_payload or {}
    actor = service._job_actor(job)
    content: MarketingContent = service._content(actor, UUID(str(payload["content_id"])))
    brand = service.session.get(MarketingBrand, content.brand_id) if content.brand_id else None
    brief = str(payload.get("prompt") or content.media_brief or content.title)
    width, height = SIZES.get(str(payload.get("size") or "square"), SIZES["square"])
    count = max(1, min(int(payload.get("count") or 1), 2))
    prompt = image_prompt(brief, brand)
    root = media_root(service.settings) / str(job.workspace_id)
    root.mkdir(parents=True, exist_ok=True)
    assets: list[str] = []
    for index in range(count):
        data = call_image_model(service.settings, prompt, width, height, transport)
        digest = hashlib.sha256(data).hexdigest()[:24]
        path = root / f"{digest}.png"
        path.write_bytes(data)
        asset = MarketingAsset(
            user_id=job.user_id,
            content_id=content.id,
            name=f"Imagem gerada {index + 1} — {content.title}"[:255],
            media_type="image/png",
            locator=f"kiko-media://{job.workspace_id}/{digest}.png",
            metadata_payload={
                "generated": True,
                "model": service.settings.ai_image_model,
                "prompt": prompt,
                "width": width,
                "height": height,
                "job_id": str(job.id),
                "created_at": utc_now().isoformat(),
            },
        )
        service.session.add(asset)
        service.session.flush()
        assets.append(str(asset.id))
    _ = brand_context  # brand profile already folded into the prompt
    return {"asset_ids": assets, "model": service.settings.ai_image_model, "prompt": prompt}


def asset_file(settings: Settings, asset: MarketingAsset, workspace_id: UUID) -> Path:
    prefix = f"kiko-media://{workspace_id}/"
    if not asset.locator.startswith(prefix):
        raise ImageGenerationError("Not a generated image of this workspace")
    name = asset.locator[len(prefix) :]
    if "/" in name or not name.endswith(".png"):
        raise ImageGenerationError("Invalid media name")
    path = media_root(settings) / str(workspace_id) / name
    if not path.is_file():
        raise ImageGenerationError("The image file is missing")
    return path
