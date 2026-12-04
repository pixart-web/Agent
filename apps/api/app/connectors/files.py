"""Cloud files (Google Drive, OneDrive, Dropbox): browse a folder and import documents into
the knowledge base as drafts. Text documents are extracted at once; scanned PDFs and images
go to local OCR. Read-only towards the provider."""

import hashlib
import json
from pathlib import Path
from uuid import UUID

import httpx
from sqlalchemy.orm import Session

from app.autonomy.common import Actor, AutopilotConflict, require_editor
from app.connectors.accounts import ConnectorService, secrets
from app.knowledge.ingestion import MAX_DOCUMENT_BYTES, DocumentIngestionError, extract_document
from app.models.autopilot import AutopilotJob
from app.models.connectors import ConnectorAccount
from app.models.knowledge import KnowledgeItem

TIMEOUT = 30
TRANSPORT: httpx.BaseTransport | None = None
GOOGLE_EXPORT = {"application/vnd.google-apps.document": ("text/plain", ".txt")}


class FilesError(AutopilotConflict):
    pass


def _get(url: str, token: str, **kwargs) -> httpx.Response:
    try:
        with httpx.Client(timeout=TIMEOUT, transport=TRANSPORT, follow_redirects=True) as client:
            response = client.request(
                kwargs.pop("method", "GET"),
                url,
                headers={"Authorization": f"Bearer {token}", **kwargs.pop("headers", {})},
                **kwargs,
            )
    except httpx.HTTPError as error:
        raise FilesError("The file service is unreachable") from error
    if response.status_code == 401:
        raise FilesError("The file service refused the credentials; reconnect it")
    if response.status_code >= 400:
        raise FilesError(f"The file service refused the request ({response.status_code})")
    return response


def list_files(account: ConnectorAccount, folder: str | None = None) -> list[dict]:
    if account.mode != "live":
        raise FilesError("This account is in simulation mode; connect it live to browse files")
    token = str(secrets(account)["access_token"])
    if account.provider == "google_drive":
        parent = folder or "root"
        response = _get(
            "https://www.googleapis.com/drive/v3/files",
            token,
            params={
                "q": f"'{parent}' in parents and trashed = false",
                "fields": "files(id,name,mimeType,size,modifiedTime)",
                "pageSize": 100,
            },
        )
        return [
            {
                "id": f["id"],
                "name": f["name"],
                "folder": f["mimeType"] == "application/vnd.google-apps.folder",
                "size": int(f.get("size") or 0),
                "modified": f.get("modifiedTime"),
            }
            for f in response.json().get("files", [])
        ]
    if account.provider == "onedrive":
        path = f"/me/drive/items/{folder}/children" if folder else "/me/drive/root/children"
        response = _get(f"https://graph.microsoft.com/v1.0{path}", token)
        return [
            {
                "id": f["id"],
                "name": f["name"],
                "folder": "folder" in f,
                "size": int(f.get("size") or 0),
                "modified": f.get("lastModifiedDateTime"),
            }
            for f in response.json().get("value", [])
        ]
    if account.provider == "dropbox":
        response = _get(
            "https://api.dropboxapi.com/2/files/list_folder",
            token,
            method="POST",
            json={"path": folder or "", "limit": 100},
        )
        return [
            {
                "id": f.get("path_lower") or f["id"],
                "name": f["name"],
                "folder": f.get(".tag") == "folder",
                "size": int(f.get("size") or 0),
                "modified": f.get("server_modified"),
            }
            for f in response.json().get("entries", [])
        ]
    raise FilesError("Not a file service")


def download(account: ConnectorAccount, file_id: str, name: str) -> tuple[str, bytes]:
    token = str(secrets(account)["access_token"])
    if account.provider == "google_drive":
        meta = _get(
            f"https://www.googleapis.com/drive/v3/files/{file_id}",
            token,
            params={"fields": "name,mimeType"},
        ).json()
        export = GOOGLE_EXPORT.get(meta.get("mimeType", ""))
        if export:
            content = _get(
                f"https://www.googleapis.com/drive/v3/files/{file_id}/export",
                token,
                params={"mimeType": export[0]},
            ).content
            return Path(meta["name"]).stem + export[1], content
        return meta.get("name") or name, _get(
            f"https://www.googleapis.com/drive/v3/files/{file_id}", token, params={"alt": "media"}
        ).content
    if account.provider == "onedrive":
        return name, _get(
            f"https://graph.microsoft.com/v1.0/me/drive/items/{file_id}/content", token
        ).content
    if account.provider == "dropbox":
        response = _get(
            "https://content.dropboxapi.com/2/files/download",
            token,
            method="POST",
            headers={"Dropbox-API-Arg": json.dumps({"path": file_id})},
        )
        return name, response.content
    raise FilesError("Not a file service")


class FileImportService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def browse(self, actor: Actor, account_id: UUID, folder: str | None) -> list[dict]:
        account = ConnectorService(self.session).get(actor, account_id)
        return list_files(account, folder)

    def import_file(
        self,
        actor: Actor,
        account_id: UUID,
        file_id: str,
        name: str,
        category: str,
        sensitivity: str,
    ) -> dict[str, object]:
        require_editor(actor)
        account = ConnectorService(self.session).get(actor, account_id)
        if account.mode != "live":
            raise FilesError("This account is in simulation mode; connect it live to import files")
        filename, content = download(account, file_id, name)
        if len(content) > MAX_DOCUMENT_BYTES * 4:
            raise FilesError("The file is too large to import")
        suffix = Path(filename).suffix.lower()
        try:
            if suffix in (".png", ".jpg", ".jpeg", ".webp"):
                raise DocumentIngestionError("Document contains no extractable text")
            text, kind = extract_document(filename, content)
        except DocumentIngestionError as error:
            if "no extractable text" not in str(error) or suffix not in (
                ".pdf",
                ".png",
                ".jpg",
                ".jpeg",
                ".webp",
            ):
                raise FilesError(str(error)) from error
            from app.ecosystem.ocr import queue_ocr  # noqa: PLC0415

            job: AutopilotJob = queue_ocr(
                self.session,
                actor.workspace_id,
                actor.user_id,
                filename,
                content,
                category,
                sensitivity,
            )
            return {"ocr_job_id": str(job.id)}
        item = KnowledgeItem(
            workspace_id=actor.workspace_id,
            created_by_user_id=actor.user_id,
            category=category,
            title=Path(filename).stem[:255] or "Documento importado",
            content=text,
            status="draft",
            sensitivity=sensitivity,
            source_type=f"file:{account.provider}",
            source_reference=f"{account.provider}:{file_id}"[:2048],
            provenance={
                "filename": filename,
                "document_type": kind,
                "byte_size": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
                "original_stored": False,
            },
        )
        self.session.add(item)
        self.session.commit()
        return {"knowledge_item_id": str(item.id)}
