"""OCR for scanned PDFs and images, entirely local: pages are rendered with pypdfium2 and read
by the local vision model (Gemma 4 on Ollama). The text becomes a draft knowledge item that a
person reviews before Kiko uses it."""

import base64
import io
from pathlib import Path
from uuid import UUID, uuid4

import httpx
from sqlalchemy.orm import Session

from app.autopilot.images import media_root
from app.core.config import get_settings
from app.core.network import is_private_endpoint
from app.models.autopilot import AutopilotJob
from app.models.knowledge import KnowledgeItem

MAX_PAGES = 20
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp"})
OCR_PROMPT = (
    "Transcreve fielmente todo o texto desta página, pela ordem de leitura, sem comentários e "
    "sem inventar. Mantém títulos, listas e tabelas em texto simples. Se não houver texto, "
    "responde apenas: (sem texto)."
)


class OcrError(ValueError):
    pass


def page_images(path: Path) -> list[bytes]:
    if path.suffix.lower() in IMAGE_SUFFIXES:
        return [path.read_bytes()]
    import pypdfium2  # noqa: PLC0415  (only needed for scanned PDFs)

    document = pypdfium2.PdfDocument(str(path))
    try:
        images = []
        for index in range(min(len(document), MAX_PAGES)):
            bitmap = document[index].render(scale=2).to_pil()
            buffer = io.BytesIO()
            bitmap.save(buffer, format="PNG")
            images.append(buffer.getvalue())
        return images
    finally:
        document.close()


def read_page(image: bytes, transport: httpx.BaseTransport | None = None) -> str:
    settings = get_settings()
    base = settings.ai_local_base_url.rstrip("/")
    if not is_private_endpoint(base):
        raise OcrError("The vision model must run on this computer or a private host")
    with httpx.Client(timeout=settings.ai_request_timeout_seconds, transport=transport) as client:
        response = client.post(
            f"{base}/api/chat",
            json={
                "model": settings.ai_local_vision_model or settings.ai_local_model,
                "stream": False,
                "keep_alive": settings.ai_local_keep_alive,
                "messages": [
                    {
                        "role": "user",
                        "content": OCR_PROMPT,
                        "images": [base64.b64encode(image).decode()],
                    }
                ],
                "options": {"temperature": 0},
            },
        )
    if response.status_code >= 400:
        raise OcrError(f"The local vision model failed ({response.status_code})")
    text = str((response.json().get("message") or {}).get("content") or "").strip()
    return "" if text == "(sem texto)" else text


def queue_ocr(
    session: Session,
    workspace_id: UUID,
    user_id: UUID,
    filename: str,
    content: bytes,
    category: str,
    sensitivity: str,
) -> AutopilotJob:
    folder = media_root(get_settings()) / "ocr"
    folder.mkdir(parents=True, exist_ok=True)
    suffix = Path(filename).suffix.lower() or ".pdf"
    path = folder / f"{uuid4().hex}{suffix}"
    path.write_bytes(content)
    job = AutopilotJob(
        workspace_id=workspace_id,
        user_id=user_id,
        kind="document_ocr",
        input_payload={
            "path": str(path),
            "filename": Path(filename).name[:255],
            "category": category,
            "sensitivity": sensitivity,
        },
    )
    session.add(job)
    session.commit()
    return job


def run_ocr(
    session: Session, job: AutopilotJob, transport: httpx.BaseTransport | None = None
) -> dict[str, object]:
    payload = job.input_payload
    path = Path(str(payload["path"]))
    root = media_root(get_settings()).resolve()
    if root not in path.resolve().parents or not path.exists():
        raise OcrError("The document is no longer available")
    try:
        pages = [read_page(image, transport) for image in page_images(path)]
    finally:
        path.unlink(missing_ok=True)
    text = "\n\n".join(f"--- Página {i + 1} ---\n{page}" for i, page in enumerate(pages) if page)
    if not text:
        raise OcrError("No text was found in the document")
    item = KnowledgeItem(
        workspace_id=job.workspace_id,
        created_by_user_id=job.user_id,
        category=str(payload.get("category") or "procedure"),
        title=Path(str(payload["filename"])).stem[:255] or "Documento digitalizado",
        content=text[:100_000],
        status="draft",
        sensitivity=str(payload.get("sensitivity") or "internal"),
        source_type="document_ocr",
        source_reference=str(payload["filename"]),
        provenance={
            "extractor": "kiko-local-vision-ocr-v1",
            "pages": len(pages),
            "original_stored": False,
        },
    )
    session.add(item)
    session.flush()
    return {"knowledge_item_id": str(item.id), "pages": len(pages)}
