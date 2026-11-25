"""Importação de zip de artefatos para um repositório espelho (spec 024).

O super admin define, por repositório, as regras (pasta do zip → pasta do repo).
Super admin e admin do workspace enviam o zip: o sandbox aplica num worktree e
devolve o diff (prévia); ao confirmar, commita com o e-mail de quem enviou, faz
push e a API enfileira a sincronização de todos os repositórios do mesmo remoto.
"""

from __future__ import annotations

import contextlib
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta, timezone
from typing import Any, BinaryIO

from app.application.use_cases.admin_scope import AdminScope, AdminScopeDeniedError
from app.domain.value_objects import validate_import_path
from app.ports.artifact_imports import (
    DEFAULT_COMMIT_MESSAGE,
    DEFAULT_IGNORE,
    MODES,
    ArtifactImportSandbox,
    ArtifactImportStore,
    ImportConfig,
    ImportRecord,
    ImportRule,
    ImportTarget,
    SandboxImportError,
)

# Brasília (sem horário de verão desde 2019): a data vai na mensagem do commit.
_BRT = timezone(timedelta(hours=-3))
MAX_RULES = 20
HISTORY_LIMIT = 20


class ArtifactImportError(Exception):
    """Erro de negócio com o código HTTP que a rota devolve."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


def parse_config(raw: dict[str, Any]) -> ImportConfig:
    """Valida o JSON da tela; ``ArtifactImportError(422)`` com a regra recusada."""
    rules_raw = raw.get("rules") or []
    if not isinstance(rules_raw, list) or not rules_raw:
        raise ArtifactImportError(422, "Cadastre pelo menos uma regra.")
    if len(rules_raw) > MAX_RULES:
        raise ArtifactImportError(422, f"No máximo {MAX_RULES} regras.")
    rules = []
    for index, item in enumerate(rules_raw, start=1):
        mode = str(item.get("mode") or "upsert")
        if mode not in MODES:
            raise ArtifactImportError(422, f"Regra {index}: modo desconhecido ({mode}).")
        try:
            source = validate_import_path(item.get("source", ""))
            target = validate_import_path(item.get("target", ""))
        except ValueError as exc:
            raise ArtifactImportError(422, f"Regra {index}: {exc}.") from exc
        rules.append(ImportRule(source=source, target=target, mode=mode))
    ignore_raw = raw.get("ignore")
    ignore = DEFAULT_IGNORE if ignore_raw is None else ignore_raw
    names = tuple(dict.fromkeys(str(name).strip() for name in ignore if str(name).strip()))
    if any("/" in name or "\\" in name for name in names):
        raise ArtifactImportError(422, "Pastas ignoradas são nomes, sem barra (ex.: $tf).")
    branch = str(raw.get("branch") or "").strip()
    if branch and (branch.startswith("-") or ".." in branch or " " in branch):
        raise ArtifactImportError(422, f"Branch inválida: {branch}.")
    message = str(raw.get("commit_message") or "").strip() or DEFAULT_COMMIT_MESSAGE
    return ImportConfig(tuple(rules), names, branch, message[:500])


def commit_message(template: str, filename: str, when: datetime) -> str:
    date = when.astimezone(_BRT).strftime("%d/%m/%Y")
    return template.replace("{zip}", filename).replace("{date}", date)


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class ImportPanel:
    targets: list[ImportTarget]
    history: list[ImportRecord]


class _Base:
    def __init__(self, store: ArtifactImportStore) -> None:
        self._store = store

    async def _target(self, workspace_id: uuid.UUID, repository_id: uuid.UUID) -> ImportTarget:
        target = await self._store.target(workspace_id, repository_id)
        if target is None:
            raise ArtifactImportError(404, "Repositório não pertence a este workspace.")
        return target

    async def _record(self, workspace_id: uuid.UUID, import_id: uuid.UUID) -> ImportRecord:
        record = await self._store.get(import_id)
        if record is None or record.workspace_id != workspace_id:
            raise ArtifactImportError(404, "Importação não encontrada.")
        return record


class GetImportPanel(_Base):
    async def execute(self, scope: AdminScope, workspace_id: uuid.UUID) -> ImportPanel:
        scope.ensure_workspace(workspace_id)
        targets = await self._store.workspace_targets(workspace_id)
        history = await self._store.history(workspace_id, HISTORY_LIMIT)
        return ImportPanel(targets=targets, history=history)


class SaveImportConfig(_Base):
    async def execute(
        self,
        scope: AdminScope,
        workspace_id: uuid.UUID,
        repository_id: uuid.UUID,
        raw: dict[str, Any] | None,
    ) -> ImportConfig | None:
        if not scope.is_super_admin:
            raise AdminScopeDeniedError("Só o super admin altera as regras de importação.")
        await self._target(workspace_id, repository_id)
        config = parse_config(raw) if raw else None
        await self._store.save_config(repository_id, config)
        await self._store.commit()
        return config


class PreviewImport(_Base):
    def __init__(self, store: ArtifactImportStore, sandbox: ArtifactImportSandbox) -> None:
        super().__init__(store)
        self._sandbox = sandbox

    async def execute(
        self,
        scope: AdminScope,
        workspace_id: uuid.UUID,
        repository_id: uuid.UUID,
        *,
        filename: str,
        size: int,
        upload: BinaryIO,
        max_bytes: int,
    ) -> tuple[ImportRecord, dict[str, Any]]:
        """Devolve o registro e o diff (``added``/``modified``) da prévia."""
        scope.ensure_workspace(workspace_id)
        name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
        if not name.lower().endswith(".zip"):
            raise ArtifactImportError(400, "Envie um arquivo .zip.")
        if size <= 0:
            raise ArtifactImportError(400, "O arquivo está vazio.")
        if size > max_bytes:
            mb = max_bytes // (1024 * 1024)
            raise ArtifactImportError(413, f"O zip passa do limite de {mb} MB.")
        target = await self._target(workspace_id, repository_id)
        if target.config is None:
            raise ArtifactImportError(409, "Este repositório não tem regras de importação.")
        if not target.sandbox_url:
            raise ArtifactImportError(409, "O repositório não está em nenhum sandbox.")
        record = ImportRecord(
            id=uuid.uuid4(),
            repository_id=repository_id,
            workspace_id=workspace_id,
            user_id=scope.user.id,
            user_email=scope.user.email,
            filename=name[:512],
            size_bytes=size,
            status="previewed",
            created_at=_now(),
        )
        await self._store.add(record)
        await self._store.commit()
        try:
            result = await self._sandbox.preview(target, record.id, upload, size)
        except SandboxImportError as exc:
            record.status, record.error, record.finished_at = "failed", str(exc), _now()
            await self._store.update(record)
            await self._store.commit()
            raise ArtifactImportError(_http_status(exc.status), str(exc)) from exc
        record.status = result.status
        record.base_commit = result.base_commit
        record.summary = {
            **result.summary,
            "added": result.added.get("total", 0),
            "modified": result.modified.get("total", 0),
        }
        if result.status == "no_changes":
            record.finished_at = _now()
        await self._store.update(record)
        await self._store.commit()
        return record, {"added": result.added, "modified": result.modified}


class ApplyImport(_Base):
    def __init__(self, store: ArtifactImportStore, sandbox: ArtifactImportSandbox) -> None:
        super().__init__(store)
        self._sandbox = sandbox

    async def execute(
        self, scope: AdminScope, workspace_id: uuid.UUID, import_id: uuid.UUID
    ) -> tuple[ImportRecord, str | None]:
        """Commit + push; devolve o registro e um aviso (clone do sandbox não avançou)."""
        scope.ensure_workspace(workspace_id)
        record = await self._record(workspace_id, import_id)
        if record.status != "previewed":
            raise ArtifactImportError(409, "Esta importação não está aguardando confirmação.")
        target = await self._target(workspace_id, record.repository_id)
        template = target.config.commit_message if target.config else DEFAULT_COMMIT_MESSAGE
        message = commit_message(template, record.filename, record.created_at or _now())
        try:
            applied = await self._sandbox.apply(
                target,
                record.id,
                message=message,
                author_name=scope.user.email.split("@", 1)[0],
                author_email=scope.user.email,
            )
        except SandboxImportError as exc:
            record.status, record.error, record.finished_at = "failed", str(exc), _now()
            await self._store.update(record)
            await self._store.commit()
            raise ArtifactImportError(_http_status(exc.status), str(exc)) from exc
        record.status, record.commit_sha, record.finished_at = "applied", applied.commit_sha, _now()
        record.summary = {**(record.summary or {}), "commit_message": message}
        await self._store.update(record)
        await self._store.enqueue_resync(target.clone_url)
        await self._store.commit()
        return record, applied.warning


class DiscardImport(_Base):
    def __init__(self, store: ArtifactImportStore, sandbox: ArtifactImportSandbox) -> None:
        super().__init__(store)
        self._sandbox = sandbox

    async def execute(
        self, scope: AdminScope, workspace_id: uuid.UUID, import_id: uuid.UUID
    ) -> ImportRecord:
        scope.ensure_workspace(workspace_id)
        record = await self._record(workspace_id, import_id)
        if record.status != "previewed":
            raise ArtifactImportError(409, "Esta importação não está aguardando confirmação.")
        target = await self._target(workspace_id, record.repository_id)
        # Se o sandbox falhar, ele limpa sozinho depois de 24 h.
        with contextlib.suppress(SandboxImportError):
            await self._sandbox.discard(target, record.id)
        updated = replace(record, status="discarded", finished_at=_now())
        await self._store.update(updated)
        await self._store.commit()
        return updated


def _http_status(sandbox_status: int) -> int:
    """Erros do zip/conflito passam como estão; falha do sandbox vira 502."""
    return sandbox_status if sandbox_status in (400, 409, 410, 413, 422) else 502
