"""Portas da importação de zip de artefatos para um repositório espelho (spec 024).

- ``ArtifactImportStore``: banco (repositórios do workspace, regras, histórico,
  fila de sincronização).
- ``ArtifactImportSandbox``: o sandbox que tem o clone (prévia, commit/push, descarte).
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, BinaryIO

MODES = ("upsert", "update_only")
DEFAULT_IGNORE = ("$tf",)
DEFAULT_COMMIT_MESSAGE = "Atualiza artefatos a partir do {zip} ({date})"


@dataclass(frozen=True)
class ImportRule:
    source: str
    target: str
    mode: str = "upsert"


@dataclass(frozen=True)
class ImportConfig:
    rules: tuple[ImportRule, ...]
    ignore: tuple[str, ...] = DEFAULT_IGNORE
    branch: str = ""  # vazio = default_branch do repositório
    commit_message: str = DEFAULT_COMMIT_MESSAGE

    def to_dict(self) -> dict[str, Any]:
        return {
            "rules": [
                {"source": rule.source, "target": rule.target, "mode": rule.mode}
                for rule in self.rules
            ],
            "ignore": list(self.ignore),
            "branch": self.branch,
            "commit_message": self.commit_message,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> ImportConfig | None:
        """Lê o JSON gravado no banco (já validado ao salvar)."""
        if not raw or not raw.get("rules"):
            return None
        return cls(
            rules=tuple(
                ImportRule(
                    source=str(rule.get("source", "")),
                    target=str(rule.get("target", "")),
                    mode=str(rule.get("mode") or "upsert"),
                )
                for rule in raw["rules"]
            ),
            ignore=tuple(str(item) for item in raw.get("ignore") or ()),
            branch=str(raw.get("branch") or ""),
            commit_message=str(raw.get("commit_message") or DEFAULT_COMMIT_MESSAGE),
        )


@dataclass(frozen=True)
class ImportTarget:
    """Repositório do workspace, com o que é preciso para falar com o sandbox."""

    repository_id: uuid.UUID
    workspace_id: uuid.UUID
    slug: str
    name: str
    alias: str
    clone_url: str
    default_branch: str
    sandbox_url: str | None  # http://host:porta do sandbox que tem o clone
    config: ImportConfig | None
    # Só preenchidos por ``ArtifactImportStore.target`` (nunca vão para a resposta HTTP).
    token: str = ""
    provider_type: str = ""

    @property
    def branch(self) -> str:
        return (self.config.branch if self.config else "") or self.default_branch or "main"


@dataclass
class ImportRecord:
    id: uuid.UUID
    repository_id: uuid.UUID
    workspace_id: uuid.UUID
    user_id: uuid.UUID | None
    user_email: str
    filename: str
    size_bytes: int
    status: str  # previewed | no_changes | applied | failed | discarded
    summary: dict[str, Any] | None = None
    base_commit: str | None = None
    commit_sha: str | None = None
    error: str | None = None
    created_at: datetime | None = None
    finished_at: datetime | None = None


@dataclass(frozen=True)
class SandboxPreview:
    status: str  # previewed | no_changes
    base_commit: str
    summary: dict[str, Any] = field(default_factory=dict)
    added: dict[str, Any] = field(default_factory=dict)
    modified: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SandboxApplied:
    commit_sha: str
    warning: str | None = None


class SandboxImportError(Exception):
    """O sandbox recusou ou falhou; ``status`` é o código HTTP dele."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class ArtifactImportStore(ABC):
    @abstractmethod
    async def workspace_targets(self, workspace_id: uuid.UUID) -> list[ImportTarget]:
        """Repositórios do workspace (sem token), ordenados pelo alias."""

    @abstractmethod
    async def target(
        self, workspace_id: uuid.UUID, repository_id: uuid.UUID
    ) -> ImportTarget | None:
        """O repositório, se pertence ao workspace, com token do provider."""

    @abstractmethod
    async def save_config(self, repository_id: uuid.UUID, config: ImportConfig | None) -> None:
        """Grava (ou apaga, com ``None``) as regras do repositório."""

    @abstractmethod
    async def add(self, record: ImportRecord) -> None: ...

    @abstractmethod
    async def update(self, record: ImportRecord) -> None: ...

    @abstractmethod
    async def get(self, import_id: uuid.UUID) -> ImportRecord | None: ...

    @abstractmethod
    async def history(self, workspace_id: uuid.UUID, limit: int) -> list[ImportRecord]:
        """Importações do workspace, mais recentes primeiro."""

    @abstractmethod
    async def enqueue_resync(self, clone_url: str) -> int:
        """``clone_repo`` para todos os repositórios desse remoto; devolve quantos."""

    @abstractmethod
    async def commit(self) -> None: ...


class ArtifactImportSandbox(ABC):
    @abstractmethod
    async def preview(
        self,
        target: ImportTarget,
        import_id: uuid.UUID,
        upload: BinaryIO,
        size: int,
    ) -> SandboxPreview:
        """Envia o zip; o sandbox aplica num worktree e devolve o diff."""

    @abstractmethod
    async def apply(
        self,
        target: ImportTarget,
        import_id: uuid.UUID,
        *,
        message: str,
        author_name: str,
        author_email: str,
    ) -> SandboxApplied:
        """Commit e push da prévia."""

    @abstractmethod
    async def discard(self, target: ImportTarget, import_id: uuid.UUID) -> None: ...
