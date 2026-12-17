"""Uso por ticket da API pública: agregação, escopo do token, período e paginação."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from app.application.use_cases.ticket_usage import (
    GetTicketUsage,
    TicketUsageScopeError,
    aggregate_ticket_usage,
)
from app.application.use_cases.workspace_report import InvalidReportPeriodError
from app.ports.api_read_tokens import ApiReadToken
from app.ports.exchange_rates import ExchangeRate
from app.ports.ticket_usage import TicketUsageSlice

from tests.fakes_reports import FakeUsdBrlRateProvider
from tests.fakes_usage_api import InMemoryTicketUsageRepository, UsageMessage

WS_A = uuid.uuid4()
WS_B = uuid.uuid4()
OTHER = uuid.uuid4()
# 2026-09-01 12:00 em São Paulo.
T0 = datetime(2026, 9, 1, 15, tzinfo=UTC)
NOW = datetime(2026, 9, 20, 15, tzinfo=UTC)
RATE = ExchangeRate(rate=5.0, quoted_on=date(2026, 9, 11), source="PTAX fake")


def _slice(
    ws: uuid.UUID,
    ticket: str,
    conv: uuid.UUID,
    model: str | None,
    *,
    questions: int = 0,
    cost: float = 0.0,
    minutes: tuple[int, int] = (0, 0),
    tokens: tuple[int, int, int, int] = (0, 0, 0, 0),
) -> TicketUsageSlice:
    return TicketUsageSlice(
        workspace_id=ws,
        ticket_number=ticket,
        conversation_id=conv,
        model=model,
        questions=questions,
        prompt_tokens=tokens[0],
        completion_tokens=tokens[1],
        cache_read_tokens=tokens[2],
        cache_write_tokens=tokens[3],
        cost_usd=cost,
        first_at=T0 + timedelta(minutes=minutes[0]),
        last_at=T0 + timedelta(minutes=minutes[1]),
    )


def _token(*ws: uuid.UUID) -> ApiReadToken:
    return ApiReadToken(uuid.uuid4(), "Copiloto", "h" * 64, ws, None, T0)


def test_aggregate_merges_conversations_and_models_of_a_ticket() -> None:
    c1, c2 = uuid.uuid4(), uuid.uuid4()
    rows = aggregate_ticket_usage(
        [
            _slice(WS_A, "123", c1, None, questions=2, minutes=(0, 30)),
            _slice(WS_A, "123", c1, "sonnet", cost=0.5, minutes=(1, 31), tokens=(100, 10, 60, 5)),
            _slice(WS_A, "123", c2, "haiku", cost=0.25, minutes=(-5, 2), tokens=(20, 2, 1, 0)),
            _slice(WS_A, " 123 ", c2, None, questions=1, minutes=(-6, -6)),
        ],
        {WS_A: "PROTEUS"},
        RATE,
    )
    assert len(rows) == 1
    row = rows[0]
    assert (row.workspace_id, row.workspace_name, row.ticket_number) == (WS_A, "PROTEUS", "123")
    assert row.models == ("haiku", "sonnet")
    assert (row.conversations, row.questions) == (2, 3)
    assert (row.prompt_tokens, row.completion_tokens) == (120, 12)
    assert (row.cache_read_tokens, row.cache_write_tokens) == (61, 5)
    assert row.cost_usd == 0.75
    assert row.cost_brl == 3.75
    # Datas no fuso de São Paulo (UTC-3).
    assert row.first_activity_at == T0 - timedelta(minutes=6)
    assert row.first_activity_at.utcoffset() == timedelta(hours=-3)
    assert row.last_activity_at == T0 + timedelta(minutes=31)


def test_aggregate_same_ticket_in_two_workspaces_gives_two_rows_sorted() -> None:
    conv = uuid.uuid4()
    rows = aggregate_ticket_usage(
        [
            _slice(WS_B, "9", conv, "opus", cost=1.0),
            _slice(WS_A, "10", conv, "opus", cost=2.0),
            _slice(WS_A, "9", conv, "opus", cost=3.0),
            _slice(WS_A, "ABC-1", conv, "opus", cost=4.0),
            # Workspace sem nome (apagado ou fora do escopo) fica de fora.
            _slice(OTHER, "9", conv, "opus", cost=99.0),
            _slice(WS_A, "   ", conv, "opus", cost=99.0),
        ],
        {WS_A: "alpha", WS_B: "Beta"},
        None,
    )
    assert [(r.workspace_name, r.ticket_number, r.cost_usd) for r in rows] == [
        ("alpha", "9", 3.0),
        ("alpha", "10", 2.0),
        ("alpha", "ABC-1", 4.0),
        ("Beta", "9", 1.0),
    ]
    assert all(r.cost_brl is None for r in rows)


def _repo() -> InMemoryTicketUsageRepository:
    repo = InMemoryTicketUsageRepository()
    repo.workspaces = {WS_A: "PROTEUS", WS_B: "SELLER", OTHER: "OUTRO"}
    for idx in range(5):
        conv = uuid.uuid4()
        repo.add_conversation(
            conv,
            WS_A,
            str(100 + idx),
            UsageMessage(conv, "user", T0 + timedelta(days=idx)),
            UsageMessage(
                conv, "assistant", T0 + timedelta(days=idx, minutes=1), "sonnet", cost_usd=1.0
            ),
        )
    conv = uuid.uuid4()
    repo.add_conversation(conv, WS_B, "900", UsageMessage(conv, "user", T0))
    conv = uuid.uuid4()
    repo.add_conversation(
        conv, OTHER, "555", UsageMessage(conv, "assistant", T0, "opus", cost_usd=50.0)
    )
    return repo


async def test_scope_all_token_workspaces_by_default_never_others() -> None:
    page = await GetTicketUsage(_repo()).execute(
        _token(WS_A, WS_B),
        workspace_id=None,
        start=date(2026, 9, 1),
        end=date(2026, 9, 30),
        now=NOW,
    )
    assert page.total == 6
    assert {r.workspace_name for r in page.rows} == {"PROTEUS", "SELLER"}
    assert "555" not in {r.ticket_number for r in page.rows}


async def test_scope_workspace_outside_token_is_denied() -> None:
    with pytest.raises(TicketUsageScopeError):
        await GetTicketUsage(_repo()).execute(
            _token(WS_A), workspace_id=OTHER, start=None, end=None, now=NOW
        )


async def test_scope_single_workspace_filter() -> None:
    page = await GetTicketUsage(_repo()).execute(
        _token(WS_A, WS_B),
        workspace_id=WS_B,
        start=date(2026, 9, 1),
        end=date(2026, 9, 30),
        now=NOW,
    )
    assert [(r.ticket_number, r.questions, r.cost_usd) for r in page.rows] == [("900", 1, 0.0)]


async def test_pagination_slices_and_keeps_total() -> None:
    uc = GetTicketUsage(_repo())
    kwargs = {"workspace_id": WS_A, "start": date(2026, 9, 1), "end": date(2026, 9, 30), "now": NOW}
    first = await uc.execute(_token(WS_A), page=1, page_size=2, **kwargs)  # type: ignore[arg-type]
    last = await uc.execute(_token(WS_A), page=3, page_size=2, **kwargs)  # type: ignore[arg-type]
    beyond = await uc.execute(_token(WS_A), page=4, page_size=2, **kwargs)  # type: ignore[arg-type]
    everything = await uc.execute(_token(WS_A), page=None, **kwargs)  # type: ignore[arg-type]
    assert [r.ticket_number for r in first.rows] == ["100", "101"]
    assert (first.total, first.page, first.page_size) == (5, 1, 2)
    assert [r.ticket_number for r in last.rows] == ["104"]
    assert beyond.rows == [] and beyond.total == 5
    assert len(everything.rows) == 5 and everything.page is None and everything.page_size is None


async def test_period_filters_messages_and_uses_rate_of_period_end() -> None:
    rates = FakeUsdBrlRateProvider({date(2026, 9, 2): 5.5})
    page = await GetTicketUsage(_repo(), rates).execute(
        _token(WS_A), workspace_id=None, start=date(2026, 9, 2), end=date(2026, 9, 3), now=NOW
    )
    assert [(r.ticket_number, r.cost_usd, r.cost_brl) for r in page.rows] == [
        ("101", 1.0, 5.5),
        ("102", 1.0, 5.5),
    ]
    assert rates.asked == [date(2026, 9, 3)]
    assert (page.start, page.end, page.timezone) == (
        date(2026, 9, 2),
        date(2026, 9, 3),
        "America/Sao_Paulo",
    )
    assert page.brl is not None and page.brl.rate == 5.5


async def test_period_cap_at_366_days() -> None:
    uc = GetTicketUsage(_repo())
    ok = await uc.execute(
        _token(WS_A), workspace_id=None, start=date(2025, 9, 20), end=date(2026, 9, 20), now=NOW
    )
    assert ok.total == 5
    with pytest.raises(InvalidReportPeriodError):
        await uc.execute(
            _token(WS_A),
            workspace_id=None,
            start=date(2025, 9, 19),
            end=date(2026, 9, 20),
            now=NOW,
        )
    with pytest.raises(InvalidReportPeriodError):
        await uc.execute(
            _token(WS_A), workspace_id=None, start=date(2026, 9, 2), end=date(2026, 9, 1), now=NOW
        )


async def test_token_with_deleted_workspace_returns_empty() -> None:
    page = await GetTicketUsage(_repo()).execute(
        _token(uuid.uuid4()), workspace_id=None, start=None, end=None, now=NOW
    )
    assert (page.rows, page.total) == ([], 0)
