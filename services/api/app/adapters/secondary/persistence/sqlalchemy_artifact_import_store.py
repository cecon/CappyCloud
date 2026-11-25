"""Adapter SQLAlchemy de ``ArtifactImportStore`` (spec 024)."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.orm_models import Repository, Sandbox
from app.infrastructure.orm_models_artifact_imports import ArtifactImport
from app.infrastructure.orm_models_workspaces import Workspace, WorkspaceRepository
from app.infrastructure.git_credentials import provider_token
from app.infrastructure.repository_sync import enqueue_clone
from app.ports.artifact_imports import (
    ArtifactImportStore,
    ImportConfig,
    ImportRecord,
    ImportTarget,
)

_FIELDS = (
    "repository_id",
    "workspace_id",
    "user_id",
    "user_email",
    "filename",
    "size_bytes",
    "status",
    "summary",
    "base_commit",
    "commit_sha",
    "error",
    "finished_at",
)


def _record(row: ArtifactImport) -> ImportRecord:
    return ImportRecord(
        id=row.id,
        repository_id=row.repository_id,
        workspace_id=row.workspace_id,
        user_id=row.user_id,
        user_email=row.user_email,
        filename=row.filename,
        size_bytes=row.size_bytes,
        status=row.status,
        summary=row.summary,
        base_commit=row.base_commit,
        commit_sha=row.commit_sha,
        error=row.error,
        created_at=row.created_at,
        finished_at=row.finished_at,
    )


def _normalize_url(url: str) -> str:
    """Mesmo remoto com ou sem ``user@`` e ``.git`` no fim."""
    value = (url or "").strip().lower().rstrip("/")
    value = value.removesuffix(".git")
    if "://" in value:
        scheme, rest = value.split("://", 1)
        value = f"{scheme}://{rest.split('@', 1)[-1]}"
    return value


class SQLAlchemyArtifactImportStore(ArtifactImportStore):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _sandbox_url(self, sandbox_id: uuid.UUID | None) -> str | None:
        if sandbox_id is None:
            return None
        sandbox = await self._session.get(Sandbox, sandbox_id)
        return f"http://{sandbox.host}:{sandbox.session_port}" if sandbox else None

    async def _rows(
        self, workspace_id: uuid.UUID, repository_id: uuid.UUID | None = None
    ) -> list[tuple[WorkspaceRepository, Repository, Workspace]]:
        stmt = (
            select(WorkspaceRepository, Repository, Workspace)
            .join(Repository, Repository.id == WorkspaceRepository.repository_id)
            .join(Workspace, Workspace.id == WorkspaceRepository.workspace_id)
            .where(WorkspaceRepository.workspace_id == workspace_id)
            .order_by(WorkspaceRepository.alias)
        )
        if repository_id is not None:
            stmt = stmt.where(WorkspaceRepository.repository_id == repository_id)
        return [(link, repo, ws) for link, repo, ws in (await self._session.execute(stmt)).all()]

    async def _target(
        self, link: WorkspaceRepository, repo: Repository, ws: Workspace, *, secrets: bool
    ) -> ImportTarget:
        token, provider_type, _ = (
            await provider_token(self._session, repo.provider_id) if secrets else ("", "", "")
        )
        return ImportTarget(
            repository_id=repo.id,
            workspace_id=link.workspace_id,
            slug=repo.slug,
            name=repo.name,
            alias=link.alias,
            clone_url=repo.clone_url,
            default_branch=repo.default_branch,
            sandbox_url=await self._sandbox_url(repo.sandbox_id or ws.sandbox_id),
            config=ImportConfig.from_dict(repo.artifact_import),
            token=token,
            provider_type=provider_type,
        )

    async def workspace_targets(self, workspace_id: uuid.UUID) -> list[ImportTarget]:
        return [
            await self._target(link, repo, ws, secrets=False)
            for link, repo, ws in await self._rows(workspace_id)
        ]

    async def target(
        self, workspace_id: uuid.UUID, repository_id: uuid.UUID
    ) -> ImportTarget | None:
        rows = await self._rows(workspace_id, repository_id)
        return await self._target(*rows[0], secrets=True) if rows else None

    async def save_config(self, repository_id: uuid.UUID, config: ImportConfig | None) -> None:
        repo = await self._session.get(Repository, repository_id)
        if repo is not None:
            repo.artifact_import = config.to_dict() if config else None

    async def add(self, record: ImportRecord) -> None:
        row = ArtifactImport(id=record.id, **{name: getattr(record, name) for name in _FIELDS})
        if record.created_at is not None:
            row.created_at = record.created_at
        self._session.add(row)
        await self._session.flush()

    async def update(self, record: ImportRecord) -> None:
        row = await self._session.get(ArtifactImport, record.id)
        if row is None:
            raise LookupError(f"importação {record.id} não existe")
        for name in _FIELDS:
            setattr(row, name, getattr(record, name))
        await self._session.flush()

    async def get(self, import_id: uuid.UUID) -> ImportRecord | None:
        row = await self._session.get(ArtifactImport, import_id)
        return _record(row) if row else None

    async def history(self, workspace_id: uuid.UUID, limit: int) -> list[ImportRecord]:
        rows = await self._session.scalars(
            select(ArtifactImport)
            .where(ArtifactImport.workspace_id == workspace_id)
            .order_by(ArtifactImport.created_at.desc())
            .limit(limit)
        )
        return [_record(row) for row in rows]

    async def enqueue_resync(self, clone_url: str) -> int:
        wanted = _normalize_url(clone_url)
        repos = await self._session.scalars(select(Repository).where(Repository.active.is_(True)))
        count = 0
        for repo in repos:
            if repo.sandbox_id and _normalize_url(repo.clone_url) == wanted:
                await enqueue_clone(self._session, repo, priority=3)
                count += 1
        return count

    async def commit(self) -> None:
        await self._session.commit()
