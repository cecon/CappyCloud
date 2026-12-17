"""Saída da API pública de uso por ticket: schemas JSON e linhas do CSV."""

from __future__ import annotations

import codecs
import csv
import io
import uuid
from collections.abc import Iterator
from datetime import date, datetime

from pydantic import BaseModel

from app.adapters.primary.http.admin_reports_schemas import BrlRateOut
from app.application.use_cases.ticket_usage import TicketUsagePage, TicketUsageRow

CSV_COLUMNS = [
    "ticket_number",
    "workspace_id",
    "workspace_name",
    "models",
    "first_activity_at",
    "last_activity_at",
    "conversations",
    "questions",
    "prompt_tokens",
    "completion_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "cost_usd",
    "cost_brl",
]
CSV_CHUNK_ROWS = 500
_FORMULA_CHARS = ("=", "+", "-", "@", "\t", "\r")


class TicketUsageOut(BaseModel):
    ticket_number: str
    workspace_id: uuid.UUID
    workspace_name: str
    models: list[str]
    first_activity_at: datetime
    last_activity_at: datetime
    conversations: int
    questions: int
    prompt_tokens: int
    completion_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: float
    cost_brl: float | None


class TicketUsageFiltersOut(BaseModel):
    workspace_id: uuid.UUID | None
    start: date
    end: date
    timezone: str


class TicketUsagePageOut(BaseModel):
    items: list[TicketUsageOut]
    total: int
    page: int
    page_size: int
    has_next: bool
    filters: TicketUsageFiltersOut
    brl: BrlRateOut | None


def _item(row: TicketUsageRow) -> TicketUsageOut:
    return TicketUsageOut(
        ticket_number=row.ticket_number,
        workspace_id=row.workspace_id,
        workspace_name=row.workspace_name,
        models=list(row.models),
        first_activity_at=row.first_activity_at,
        last_activity_at=row.last_activity_at,
        conversations=row.conversations,
        questions=row.questions,
        prompt_tokens=row.prompt_tokens,
        completion_tokens=row.completion_tokens,
        cache_read_tokens=row.cache_read_tokens,
        cache_write_tokens=row.cache_write_tokens,
        cost_usd=row.cost_usd,
        cost_brl=row.cost_brl,
    )


def page_out(result: TicketUsagePage, workspace_id: uuid.UUID | None) -> TicketUsagePageOut:
    page = result.page or 1
    page_size = result.page_size or len(result.rows)
    return TicketUsagePageOut(
        items=[_item(row) for row in result.rows],
        total=result.total,
        page=page,
        page_size=page_size,
        has_next=page * page_size < result.total,
        filters=TicketUsageFiltersOut(
            workspace_id=workspace_id,
            start=result.start,
            end=result.end,
            timezone=result.timezone,
        ),
        brl=BrlRateOut.model_validate(result.brl) if result.brl else None,
    )


def _cell(text: str) -> str:
    """Texto livre não vira fórmula no Excel (``=``, ``+``, ``-``, ``@`` no início)."""
    return f"'{text}" if text[:1] in _FORMULA_CHARS else text


def _csv_values(row: TicketUsageRow) -> list[str | int]:
    return [
        _cell(row.ticket_number),
        str(row.workspace_id),
        _cell(row.workspace_name),
        _cell(", ".join(row.models)),
        row.first_activity_at.isoformat(timespec="seconds"),
        row.last_activity_at.isoformat(timespec="seconds"),
        row.conversations,
        row.questions,
        row.prompt_tokens,
        row.completion_tokens,
        row.cache_read_tokens,
        row.cache_write_tokens,
        f"{row.cost_usd:.6f}",
        "" if row.cost_brl is None else f"{row.cost_brl:.2f}",
    ]


def csv_chunks(result: TicketUsagePage) -> Iterator[bytes]:
    """UTF-8 com BOM (Excel) e ``;`` como separador, como o CSV do relatório de uso."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    yield codecs.BOM_UTF8 + buffer.getvalue().encode("utf-8")
    for idx in range(0, len(result.rows), CSV_CHUNK_ROWS):
        buffer.seek(0)
        buffer.truncate()
        for row in result.rows[idx : idx + CSV_CHUNK_ROWS]:
            writer.writerow(_csv_values(row))
        yield buffer.getvalue().encode("utf-8")


def csv_filename(result: TicketUsagePage) -> str:
    return f"uso-por-ticket-{result.start.isoformat()}-{result.end.isoformat()}.csv"
