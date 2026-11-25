"""Fakes em memória das portas de importação de artefatos (spec 024)."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime
from typing import BinaryIO

from app.ports.artifact_imports import (
    ArtifactImportSandbox,
    ArtifactImportStore,
    ImportConfig,
    ImportRecord,
    ImportTarget,
    SandboxApplied,
    SandboxImportError,
    SandboxPreview,
)

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class InMemoryArtifactImportStore(ArtifactImportStore):
    def __init__(self) -> None:
        # (workspace_id, repository_id) -> alvo com token
        self.targets: dict[tuple[uuid.UUID, uuid.UUID], ImportTarget] = {}
        self.records: dict[uuid.UUID, ImportRecord] = {}
        self.resynced: list[str] = []
        self.commits = 0

    def link(self, target: ImportTarget) -> None:
        self.targets[(target.workspace_id, target.repository_id)] = target

    async def workspace_targets(self, workspace_id: uuid.UUID) -> list[ImportTarget]:
        found = [t for (ws, _), t in self.targets.items() if ws == workspace_id]
        return [
            replace(t, token="", provider_type="") for t in sorted(found, key=lambda t: t.alias)
        ]

    async def target(
        self, workspace_id: uuid.UUID, repository_id: uuid.UUID
    ) -> ImportTarget | None:
        return self.targets.get((workspace_id, repository_id))

    async def save_config(self, repository_id: uuid.UUID, config: ImportConfig | None) -> None:
        for key, target in self.targets.items():
            if target.repository_id == repository_id:
                self.targets[key] = replace(target, config=config)

    async def add(self, record: ImportRecord) -> None:
        self.records[record.id] = replace(record)

    async def update(self, record: ImportRecord) -> None:
        if record.id not in self.records:
            raise LookupError(f"importação {record.id} não existe")
        self.records[record.id] = replace(record)

    async def get(self, import_id: uuid.UUID) -> ImportRecord | None:
        record = self.records.get(import_id)
        return replace(record) if record else None

    async def history(self, workspace_id: uuid.UUID, limit: int) -> list[ImportRecord]:
        rows = [r for r in self.records.values() if r.workspace_id == workspace_id]
        rows.sort(key=lambda r: r.created_at or _EPOCH, reverse=True)
        return [replace(r) for r in rows[:limit]]

    async def enqueue_resync(self, clone_url: str) -> int:
        self.resynced.append(clone_url)
        return sum(1 for t in self.targets.values() if t.clone_url == clone_url)

    async def commit(self) -> None:
        self.commits += 1


class FakeArtifactImportSandbox(ArtifactImportSandbox):
    def __init__(self) -> None:
        self.previews: list[tuple[str, uuid.UUID, bytes]] = []
        self.applied: list[dict[str, str]] = []
        self.discarded: list[uuid.UUID] = []
        self.result = SandboxPreview(
            status="previewed",
            base_commit="abc123",
            summary={"written": 2, "unchanged": 5, "ignored": 1},
            added={"total": 1, "files": ["NFSE/novo.prw"]},
            modified={"total": 1, "files": ["NFSE/velho.prw"]},
        )
        self.fail_preview: SandboxImportError | None = None
        self.fail_apply: SandboxImportError | None = None
        self.fail_discard: SandboxImportError | None = None

    async def preview(
        self, target: ImportTarget, import_id: uuid.UUID, upload: BinaryIO, size: int
    ) -> SandboxPreview:
        if self.fail_preview:
            raise self.fail_preview
        upload.seek(0)
        self.previews.append((target.slug, import_id, upload.read()))
        return self.result

    async def apply(
        self,
        target: ImportTarget,
        import_id: uuid.UUID,
        *,
        message: str,
        author_name: str,
        author_email: str,
    ) -> SandboxApplied:
        if self.fail_apply:
            raise self.fail_apply
        self.applied.append(
            {
                "slug": target.slug,
                "message": message,
                "author": f"{author_name} <{author_email}>",
                "token": target.token,
            }
        )
        return SandboxApplied(commit_sha="def456", warning=None)

    async def discard(self, target: ImportTarget, import_id: uuid.UUID) -> None:
        if self.fail_discard:
            raise self.fail_discard
        self.discarded.append(import_id)
