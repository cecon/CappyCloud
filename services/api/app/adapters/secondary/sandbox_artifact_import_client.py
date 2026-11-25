"""Adapter HTTP de ``ArtifactImportSandbox``: fala com ``artifact_import_handler.js``.

O token do provider vai só para o sandbox (cabeçalho/corpo internos), como no
``clone_repo``; nunca volta para quem chamou a API.
"""

from __future__ import annotations

import base64
import json
import uuid
from collections.abc import AsyncIterator
from typing import Any, BinaryIO

import httpx

from app.ports.artifact_imports import (
    ArtifactImportSandbox,
    ImportTarget,
    SandboxApplied,
    SandboxImportError,
    SandboxPreview,
)

CHUNK = 1024 * 1024
TIMEOUT = httpx.Timeout(900, connect=10)


def _url(target: ImportTarget, import_id: uuid.UUID, suffix: str = "") -> str:
    if not target.sandbox_url:
        raise SandboxImportError(409, "O repositório não está em nenhum sandbox.")
    return f"{target.sandbox_url}/repos/{target.slug}/artifact-imports/{import_id}{suffix}"


def _remote(target: ImportTarget) -> dict[str, str]:
    return {
        "clone_url": target.clone_url,
        "token": target.token,
        "provider_type": target.provider_type,
    }


def _body(response: httpx.Response) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        data = {}
    if response.status_code >= 400:
        message = data.get("error") if isinstance(data, dict) else None
        raise SandboxImportError(response.status_code, message or f"sandbox: {response.text}")
    return data if isinstance(data, dict) else {}


async def _chunks(upload: BinaryIO) -> AsyncIterator[bytes]:
    upload.seek(0)
    while chunk := upload.read(CHUNK):
        yield chunk


class SandboxArtifactImportClient(ArtifactImportSandbox):
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=TIMEOUT, transport=self._transport)

    async def _send(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        try:
            async with self._client() as client:
                response = await client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise SandboxImportError(502, f"sandbox não respondeu: {exc}") from exc
        return _body(response)

    async def preview(
        self, target: ImportTarget, import_id: uuid.UUID, upload: BinaryIO, size: int
    ) -> SandboxPreview:
        config = target.config.to_dict() if target.config else {}
        header = {**config, "branch": target.branch, **_remote(target)}
        encoded = base64.b64encode(json.dumps(header).encode()).decode()
        data = await self._send(
            "POST",
            _url(target, import_id),
            content=_chunks(upload),
            headers={
                "Content-Type": "application/zip",
                "Content-Length": str(size),
                "X-Artifact-Import": encoded,
            },
        )
        return SandboxPreview(
            status=str(data.get("status") or "previewed"),
            base_commit=str(data.get("base_commit") or ""),
            summary=data.get("summary") or {},
            added=data.get("added") or {},
            modified=data.get("modified") or {},
        )

    async def apply(
        self,
        target: ImportTarget,
        import_id: uuid.UUID,
        *,
        message: str,
        author_name: str,
        author_email: str,
    ) -> SandboxApplied:
        data = await self._send(
            "POST",
            _url(target, import_id, "/apply"),
            json={
                "message": message,
                "author_name": author_name,
                "author_email": author_email,
                **_remote(target),
            },
        )
        return SandboxApplied(
            commit_sha=str(data.get("commit_sha") or ""), warning=data.get("warning")
        )

    async def discard(self, target: ImportTarget, import_id: uuid.UUID) -> None:
        await self._send("DELETE", _url(target, import_id))
