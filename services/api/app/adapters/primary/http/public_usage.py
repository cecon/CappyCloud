"""API pública (somente leitura) de uso por ticket, protegida por token de leitura.

  GET /public/usage/tickets?from=YYYY-MM-DD&to=YYYY-MM-DD&workspace_id=&page=&page_size=
      &format=json|csv

``Authorization: Bearer cappy_read_…``. Sem token, token desconhecido ou
revogado → 401. ``workspace_id`` fora da lista do token → 403. JSON paginado
com ``total``; CSV traz todas as linhas do filtro. Custos vêm de
``messages.cost_usd``; R$ pela PTAX. Tokens: ``/admin/api-tokens``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.primary.http._public_usage_format import (
    TicketUsagePageOut,
    csv_chunks,
    csv_filename,
    page_out,
)
from app.adapters.primary.http.admin_api_tokens import Tokens
from app.adapters.primary.http.admin_reports import Rates
from app.adapters.primary.http.deps import get_db_session
from app.adapters.secondary.persistence.sqlalchemy_ticket_usage_repo import (
    SQLAlchemyTicketUsageRepository,
)
from app.application.use_cases.api_read_tokens import (
    AuthenticateApiReadToken,
    InvalidApiReadTokenError,
)
from app.application.use_cases.ticket_usage import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    GetTicketUsage,
    TicketUsageScopeError,
)
from app.application.use_cases.workspace_report import InvalidReportPeriodError
from app.ports.api_read_tokens import ApiReadToken
from app.ports.ticket_usage import TicketUsageRepository

router = APIRouter(prefix="/public/usage", tags=["public"])


def get_ticket_usage_repo(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TicketUsageRepository:
    return SQLAlchemyTicketUsageRepository(session)


def _bearer(request: Request) -> str:
    scheme, _, value = request.headers.get("Authorization", "").partition(" ")
    return value if scheme.lower() == "bearer" else ""


async def get_read_token(request: Request, tokens: Tokens) -> ApiReadToken:
    try:
        return await AuthenticateApiReadToken(tokens).execute(_bearer(request), datetime.now(UTC))
    except InvalidApiReadTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


@router.get("/tickets", response_model=TicketUsagePageOut)
async def ticket_usage(
    token: Annotated[ApiReadToken, Depends(get_read_token)],
    repo: Annotated[TicketUsageRepository, Depends(get_ticket_usage_repo)],
    rates: Rates,
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
    workspace_id: uuid.UUID | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    format: Literal["json", "csv"] = "json",
) -> Response | TicketUsagePageOut:
    try:
        result = await GetTicketUsage(repo, rates).execute(
            token,
            workspace_id=workspace_id,
            start=start,
            end=end,
            now=datetime.now(UTC),
            page=None if format == "csv" else page,
            page_size=page_size,
        )
    except TicketUsageScopeError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except InvalidReportPeriodError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if format == "csv":
        return StreamingResponse(
            csv_chunks(result),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{csv_filename(result)}"'},
        )
    return page_out(result, workspace_id)
