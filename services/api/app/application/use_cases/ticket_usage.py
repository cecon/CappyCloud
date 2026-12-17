"""Uso por ticket para a API pública: uma linha por chamado e workspace.

Mesmas regras do relatório de uso: período em dias de ``America/Sao_Paulo``
(máximo de 366), pergunta = mensagem do usuário, custo = soma de
``messages.cost_usd`` gravado pelo runtime e R$ pela PTAX do último dia útil
até o fim do período. Só entram conversas com ``ticket_number`` preenchido e
mensagens dentro do período. O token só lê os workspaces da sua lista.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime

from app.application.use_cases._workspace_report_metrics import REPORT_TZ, period_bounds
from app.application.use_cases._workspace_report_teams import money
from app.application.use_cases.workspace_report import resolve_period
from app.ports.api_read_tokens import ApiReadToken
from app.ports.exchange_rates import ExchangeRate, UsdBrlRateProvider
from app.ports.ticket_usage import TicketUsageRepository, TicketUsageSlice

DEFAULT_PAGE_SIZE = 100
MAX_PAGE_SIZE = 1000


class TicketUsageScopeError(Exception):
    """Workspace pedido fora da lista do token (403)."""


@dataclass(frozen=True)
class TicketUsageRow:
    workspace_id: uuid.UUID
    workspace_name: str
    ticket_number: str
    models: tuple[str, ...]
    first_activity_at: datetime
    last_activity_at: datetime
    conversations: int
    questions: int
    prompt_tokens: int
    completion_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: float
    # ``None`` quando a fonte do câmbio não respondeu.
    cost_brl: float | None


@dataclass(frozen=True)
class TicketUsagePage:
    rows: list[TicketUsageRow]
    total: int
    # ``page``/``page_size`` são ``None`` quando todas as linhas vêm juntas (CSV).
    page: int | None
    page_size: int | None
    start: date
    end: date
    timezone: str
    brl: ExchangeRate | None


def _ticket_key(ticket: str) -> tuple[int, int, str]:
    """Números de chamado em ordem numérica; o resto depois, em ordem alfabética."""
    return (0, int(ticket), "") if ticket.isdigit() else (1, 0, ticket)


def aggregate_ticket_usage(
    slices: Sequence[TicketUsageSlice],
    names: dict[uuid.UUID, str],
    rate: ExchangeRate | None,
) -> list[TicketUsageRow]:
    """Junta as fatias por (workspace, ticket). Ordem: workspace, depois chamado."""
    groups: dict[tuple[uuid.UUID, str], list[TicketUsageSlice]] = {}
    for part in slices:
        ticket = part.ticket_number.strip()
        if ticket and part.workspace_id in names:
            groups.setdefault((part.workspace_id, ticket), []).append(part)
    rows: list[TicketUsageRow] = []
    for (ws_id, ticket), parts in groups.items():
        cost = money(sum(p.cost_usd for p in parts))
        rows.append(
            TicketUsageRow(
                workspace_id=ws_id,
                workspace_name=names[ws_id],
                ticket_number=ticket,
                models=tuple(sorted({p.model for p in parts if p.model})),
                first_activity_at=min(p.first_at for p in parts).astimezone(REPORT_TZ),
                last_activity_at=max(p.last_at for p in parts).astimezone(REPORT_TZ),
                conversations=len({p.conversation_id for p in parts}),
                questions=sum(p.questions for p in parts),
                prompt_tokens=sum(p.prompt_tokens for p in parts),
                completion_tokens=sum(p.completion_tokens for p in parts),
                cache_read_tokens=sum(p.cache_read_tokens for p in parts),
                cache_write_tokens=sum(p.cache_write_tokens for p in parts),
                cost_usd=cost,
                cost_brl=round(cost * rate.rate, 2) if rate else None,
            )
        )
    rows.sort(
        key=lambda r: (r.workspace_name.lower(), str(r.workspace_id), _ticket_key(r.ticket_number))
    )
    return rows


class GetTicketUsage:
    def __init__(
        self, repo: TicketUsageRepository, rates: UsdBrlRateProvider | None = None
    ) -> None:
        self._repo = repo
        self._rates = rates

    async def execute(
        self,
        token: ApiReadToken,
        *,
        workspace_id: uuid.UUID | None,
        start: date | None,
        end: date | None,
        now: datetime,
        page: int | None = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> TicketUsagePage:
        """``page=None`` devolve todas as linhas do filtro (exportação CSV)."""
        if workspace_id is not None and workspace_id not in token.workspace_ids:
            raise TicketUsageScopeError("Este token não tem acesso a este workspace.")
        today = now.astimezone(REPORT_TZ).date()
        start, end = resolve_period(start, end, today)
        wanted = [workspace_id] if workspace_id is not None else list(token.workspace_ids)
        names = await self._repo.workspace_names(wanted)
        ids = [ws_id for ws_id in wanted if ws_id in names]
        since, until = period_bounds(start, end)
        slices = await self._repo.list_ticket_slices(ids, since, until) if ids else []
        rate = await self._rates.rate_on_or_before(min(end, today)) if self._rates else None
        rows = aggregate_ticket_usage(slices, names, rate)
        total = len(rows)
        if page is not None:
            offset = (page - 1) * page_size
            rows = rows[offset : offset + page_size]
        return TicketUsagePage(
            rows=rows,
            total=total,
            page=page,
            page_size=page_size if page is not None else None,
            start=start,
            end=end,
            timezone=str(REPORT_TZ),
            brl=rate,
        )
