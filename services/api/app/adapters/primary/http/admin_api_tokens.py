"""Admin: tokens de leitura da API pública de uso (``/api/public/usage``).

  GET    /admin/api-tokens               → lista (sem o token)
  POST   /admin/api-tokens               → cria; o token em claro vem só nesta resposta
  POST   /admin/api-tokens/{id}/revoke   → revoga (idempotente)

Só ADMIN global. Quem cria só libera workspaces que enxerga no relatório de uso.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.primary.http.admin_reports import Repo as ReportRepo
from app.adapters.primary.http.deps import get_db_session
from app.adapters.primary.http.deps_auth import get_admin_scope
from app.adapters.secondary.persistence.sqlalchemy_api_read_token_repo import (
    SQLAlchemyApiReadTokenRepository,
)
from app.application.use_cases.admin_scope import AdminScope
from app.application.use_cases.api_read_tokens import (
    MAX_WORKSPACES_PER_TOKEN,
    NAME_MAX_CHARS,
    ApiReadTokenNotFoundError,
    CreateApiReadToken,
    InvalidApiReadTokenInputError,
    ListApiReadTokens,
    RevokeApiReadToken,
)
from app.application.use_cases.workspace_report import (
    ReportViewer,
    WorkspaceReportAccessDeniedError,
    WorkspaceReportNotFoundError,
)
from app.ports.api_read_tokens import ApiReadToken, ApiReadTokenRepository

router = APIRouter(prefix="/admin/api-tokens", tags=["admin"])


def get_api_read_token_repo(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ApiReadTokenRepository:
    return SQLAlchemyApiReadTokenRepository(session)


Tokens = Annotated[ApiReadTokenRepository, Depends(get_api_read_token_repo)]


async def require_global_admin(
    scope: Annotated[AdminScope, Depends(get_admin_scope)],
) -> AdminScope:
    if not scope.is_global:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Só administradores globais gerenciam tokens da API.",
        )
    return scope


GlobalAdmin = Annotated[AdminScope, Depends(require_global_admin)]


class ApiReadTokenIn(BaseModel):
    name: str = Field(max_length=NAME_MAX_CHARS)
    workspace_ids: list[uuid.UUID] = Field(max_length=MAX_WORKSPACES_PER_TOKEN)


class ApiReadTokenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    workspace_ids: list[uuid.UUID]
    created_by: uuid.UUID | None
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class ApiReadTokenCreatedOut(ApiReadTokenOut):
    # Mostrado uma única vez; não dá para recuperar depois.
    token: str


def _out(token: ApiReadToken) -> ApiReadTokenOut:
    return ApiReadTokenOut(
        id=token.id,
        name=token.name,
        workspace_ids=list(token.workspace_ids),
        created_by=token.created_by,
        created_at=token.created_at,
        last_used_at=token.last_used_at,
        revoked_at=token.revoked_at,
    )


@router.get("", response_model=list[ApiReadTokenOut])
async def list_api_tokens(_admin: GlobalAdmin, tokens: Tokens) -> list[ApiReadTokenOut]:
    return [_out(token) for token in await ListApiReadTokens(tokens).execute()]


@router.post("", response_model=ApiReadTokenCreatedOut, status_code=status.HTTP_201_CREATED)
async def create_api_token(
    admin: GlobalAdmin, tokens: Tokens, reports: ReportRepo, body: ApiReadTokenIn
) -> ApiReadTokenCreatedOut:
    viewer = ReportViewer(user_id=admin.user.id, is_super_admin=admin.is_super_admin)
    try:
        created = await CreateApiReadToken(tokens, reports).execute(
            viewer, name=body.name, workspace_ids=body.workspace_ids, now=datetime.now(UTC)
        )
    except WorkspaceReportAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except WorkspaceReportNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidApiReadTokenInputError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ApiReadTokenCreatedOut(**_out(created.token).model_dump(), token=created.plain_token)


@router.post("/{token_id}/revoke", response_model=ApiReadTokenOut)
async def revoke_api_token(
    _admin: GlobalAdmin, tokens: Tokens, token_id: uuid.UUID
) -> ApiReadTokenOut:
    try:
        revoked = await RevokeApiReadToken(tokens).execute(token_id, datetime.now(UTC))
    except ApiReadTokenNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _out(revoked)
