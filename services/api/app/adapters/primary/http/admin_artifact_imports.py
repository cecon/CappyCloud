"""Importar zip de artefatos para um repositório espelho do workspace (spec 024).

  GET    /admin/workspaces/{id}/artifact-imports                         → repositórios + histórico
  PUT    /admin/workspaces/{id}/artifact-imports/repositories/{repo}/config → regras (super admin)
  POST   /admin/workspaces/{id}/artifact-imports/repositories/{repo}     → envia o zip (prévia)
  POST   /admin/workspaces/{id}/artifact-imports/{import_id}/apply       → commit + push
  DELETE /admin/workspaces/{id}/artifact-imports/{import_id}             → descarta a prévia

Super admin ou admin do workspace (``require_workspace_manager``).
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.primary.http.deps import get_db_session
from app.adapters.primary.http.deps_auth import require_workspace_manager
from app.adapters.secondary.persistence.sqlalchemy_artifact_import_store import (
    SQLAlchemyArtifactImportStore,
)
from app.adapters.secondary.sandbox_artifact_import_client import SandboxArtifactImportClient
from app.application.use_cases.admin_scope import AdminScope, AdminScopeDeniedError
from app.application.use_cases.artifact_imports import (
    ApplyImport,
    ArtifactImportError,
    DiscardImport,
    GetImportPanel,
    PreviewImport,
    SaveImportConfig,
)
from app.infrastructure.config import get_settings
from app.ports.artifact_imports import (
    ArtifactImportSandbox,
    ArtifactImportStore,
    ImportConfig,
    ImportRecord,
    ImportTarget,
)

router = APIRouter(prefix="/admin/workspaces/{workspace_id}/artifact-imports", tags=["admin"])


def get_artifact_import_store(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ArtifactImportStore:
    return SQLAlchemyArtifactImportStore(session)


def get_artifact_import_sandbox() -> ArtifactImportSandbox:
    return SandboxArtifactImportClient()


def get_artifact_import_max_bytes() -> int:
    return get_settings().artifact_import_max_mb * 1024 * 1024


Scope = Annotated[AdminScope, Depends(require_workspace_manager)]
Store = Annotated[ArtifactImportStore, Depends(get_artifact_import_store)]
Sandbox = Annotated[ArtifactImportSandbox, Depends(get_artifact_import_sandbox)]


def _config(config: ImportConfig | None) -> dict[str, Any] | None:
    return config.to_dict() if config else None


def _target(target: ImportTarget) -> dict[str, Any]:
    return {
        "repository_id": str(target.repository_id),
        "slug": target.slug,
        "name": target.name,
        "alias": target.alias,
        "branch": target.branch,
        "has_sandbox": bool(target.sandbox_url),
        "config": _config(target.config),
    }


def _record(record: ImportRecord) -> dict[str, Any]:
    return {
        "id": str(record.id),
        "repository_id": str(record.repository_id),
        "user_email": record.user_email,
        "filename": record.filename,
        "size_bytes": record.size_bytes,
        "status": record.status,
        "summary": record.summary or {},
        "base_commit": record.base_commit,
        "commit_sha": record.commit_sha,
        "error": record.error,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "finished_at": record.finished_at.isoformat() if record.finished_at else None,
    }


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, AdminScopeDeniedError):
        return HTTPException(status_code=403, detail=str(exc))
    assert isinstance(exc, ArtifactImportError)
    return HTTPException(status_code=exc.status_code, detail=str(exc))


@router.get("")
async def import_panel(workspace_id: uuid.UUID, scope: Scope, store: Store) -> dict[str, Any]:
    try:
        panel = await GetImportPanel(store).execute(scope, workspace_id)
    except (AdminScopeDeniedError, ArtifactImportError) as exc:
        raise _http(exc) from exc
    return {
        "can_configure": scope.is_super_admin,
        "max_mb": get_settings().artifact_import_max_mb,
        "repositories": [_target(target) for target in panel.targets],
        "imports": [_record(record) for record in panel.history],
    }


@router.put("/repositories/{repository_id}/config")
async def save_config(
    workspace_id: uuid.UUID,
    repository_id: uuid.UUID,
    scope: Scope,
    store: Store,
    body: Annotated[dict[str, Any] | None, Body()] = None,
) -> dict[str, Any]:
    """Corpo ``null`` (ou sem regras) desliga a importação para o repositório."""
    try:
        config = await SaveImportConfig(store).execute(
            scope, workspace_id, repository_id, body if body and body.get("rules") else None
        )
    except (AdminScopeDeniedError, ArtifactImportError) as exc:
        raise _http(exc) from exc
    return {"config": _config(config)}


@router.post("/repositories/{repository_id}")
async def upload_zip(
    workspace_id: uuid.UUID,
    repository_id: uuid.UUID,
    scope: Scope,
    store: Store,
    sandbox: Sandbox,
    max_bytes: Annotated[int, Depends(get_artifact_import_max_bytes)],
    file: Annotated[UploadFile, File()],
) -> dict[str, Any]:
    file.file.seek(0, 2)
    size = file.file.tell()
    try:
        record, diff = await PreviewImport(store, sandbox).execute(
            scope,
            workspace_id,
            repository_id,
            filename=file.filename or "",
            size=size,
            upload=file.file,
            max_bytes=max_bytes,
        )
    except (AdminScopeDeniedError, ArtifactImportError) as exc:
        raise _http(exc) from exc
    return {"import": _record(record), **diff}


@router.post("/{import_id}/apply")
async def apply_import(
    workspace_id: uuid.UUID, import_id: uuid.UUID, scope: Scope, store: Store, sandbox: Sandbox
) -> dict[str, Any]:
    try:
        record, warning = await ApplyImport(store, sandbox).execute(scope, workspace_id, import_id)
    except (AdminScopeDeniedError, ArtifactImportError) as exc:
        raise _http(exc) from exc
    return {"import": _record(record), "warning": warning}


@router.delete("/{import_id}")
async def discard_import(
    workspace_id: uuid.UUID, import_id: uuid.UUID, scope: Scope, store: Store, sandbox: Sandbox
) -> dict[str, Any]:
    try:
        record = await DiscardImport(store, sandbox).execute(scope, workspace_id, import_id)
    except (AdminScopeDeniedError, ArtifactImportError) as exc:
        raise _http(exc) from exc
    return {"import": _record(record)}
