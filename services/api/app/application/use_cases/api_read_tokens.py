"""Tokens de leitura da API pública de uso: criar, listar, revogar e autenticar.

O token em claro (``cappy_read_…``) só aparece na resposta de criação. No banco
fica o sha256, como no disparo de routines por API. Cada token lê uma lista
explícita de workspaces, e quem cria só pode liberar workspaces que enxerga no
relatório de uso (super admin enxerga todos).
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from app.application.use_cases.workspace_report import (
    ReportViewer,
    WorkspaceReportAccessDeniedError,
    WorkspaceReportNotFoundError,
    visible_workspaces,
)
from app.ports.api_read_tokens import ApiReadToken, ApiReadTokenRepository
from app.ports.workspace_report import WorkspaceReportRepository

TOKEN_PREFIX = "cappy_read_"
NAME_MAX_CHARS = 128
MAX_WORKSPACES_PER_TOKEN = 100


class InvalidApiReadTokenError(Exception):
    """Token ausente, desconhecido ou revogado (401)."""


class ApiReadTokenNotFoundError(Exception):
    """Token inexistente na revogação (404)."""


class InvalidApiReadTokenInputError(ValueError):
    """Nome ou lista de workspaces inválidos na criação (422)."""


@dataclass(frozen=True)
class CreatedApiReadToken:
    token: ApiReadToken
    # Valor em claro: mostrado uma única vez, nunca gravado.
    plain_token: str


def hash_token(plain: str) -> str:
    return hashlib.sha256(plain.encode()).hexdigest()


def new_plain_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def _clean_name(name: str) -> str:
    cleaned = " ".join(name.split())
    if not cleaned:
        raise InvalidApiReadTokenInputError("Dê um nome ao token (ex.: Copiloto - Zendesk).")
    if len(cleaned) > NAME_MAX_CHARS:
        raise InvalidApiReadTokenInputError(
            f"O nome pode ter no máximo {NAME_MAX_CHARS} caracteres."
        )
    return cleaned


def _unique(ids: Sequence[uuid.UUID]) -> tuple[uuid.UUID, ...]:
    unique = tuple(dict.fromkeys(ids))
    if not unique:
        raise InvalidApiReadTokenInputError("Escolha ao menos um workspace para o token.")
    if len(unique) > MAX_WORKSPACES_PER_TOKEN:
        raise InvalidApiReadTokenInputError(
            f"Um token pode ler no máximo {MAX_WORKSPACES_PER_TOKEN} workspaces."
        )
    return unique


class CreateApiReadToken:
    def __init__(self, tokens: ApiReadTokenRepository, reports: WorkspaceReportRepository) -> None:
        self._tokens = tokens
        self._reports = reports

    async def execute(
        self,
        viewer: ReportViewer,
        *,
        name: str,
        workspace_ids: Sequence[uuid.UUID],
        now: datetime,
    ) -> CreatedApiReadToken:
        cleaned = _clean_name(name)
        wanted = _unique(workspace_ids)
        visible = {ws.id for ws in await visible_workspaces(self._reports, viewer)}
        missing = [ws_id for ws_id in wanted if ws_id not in visible]
        if missing:
            existing = {ws.id for ws in await self._reports.list_workspaces()}
            if all(ws_id in existing for ws_id in missing):
                raise WorkspaceReportAccessDeniedError("Sem acesso a um dos workspaces escolhidos.")
            raise WorkspaceReportNotFoundError("Workspace não encontrado.")
        plain = new_plain_token()
        saved = await self._tokens.add(
            ApiReadToken(
                id=uuid.uuid4(),
                name=cleaned,
                token_hash=hash_token(plain),
                workspace_ids=wanted,
                created_by=viewer.user_id,
                created_at=now,
            )
        )
        return CreatedApiReadToken(token=saved, plain_token=plain)


class ListApiReadTokens:
    def __init__(self, tokens: ApiReadTokenRepository) -> None:
        self._tokens = tokens

    async def execute(self) -> list[ApiReadToken]:
        return await self._tokens.list_all()


class RevokeApiReadToken:
    def __init__(self, tokens: ApiReadTokenRepository) -> None:
        self._tokens = tokens

    async def execute(self, token_id: uuid.UUID, now: datetime) -> ApiReadToken:
        revoked = await self._tokens.revoke(token_id, now)
        if revoked is None:
            raise ApiReadTokenNotFoundError("Token não encontrado.")
        return revoked


class AuthenticateApiReadToken:
    """Valida o Bearer e registra o uso. Qualquer falha vira o mesmo 401."""

    def __init__(self, tokens: ApiReadTokenRepository) -> None:
        self._tokens = tokens

    async def execute(self, plain: str | None, now: datetime) -> ApiReadToken:
        plain = (plain or "").strip()
        if not plain:
            raise InvalidApiReadTokenError("Token de acesso ausente.")
        token = await self._tokens.get_by_hash(hash_token(plain))
        if token is None or token.is_revoked:
            raise InvalidApiReadTokenError("Token de acesso inválido ou revogado.")
        await self._tokens.touch(token.id, now)
        return token
