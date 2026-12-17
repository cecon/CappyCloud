"""Contrato das ports da API pública de uso: fakes em memória e SQLAlchemy (SQLite)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from app.adapters.secondary.persistence.sqlalchemy_api_read_token_repo import (
    SQLAlchemyApiReadTokenRepository,
)
from app.adapters.secondary.persistence.sqlalchemy_ticket_usage_repo import (
    SQLAlchemyTicketUsageRepository,
)
from app.infrastructure.orm_models import Base, Conversation, Message, Sandbox
from app.infrastructure.orm_models import User as UserORM
from app.infrastructure.orm_models_workspaces import Workspace
from app.ports.api_read_tokens import ApiReadToken, ApiReadTokenRepository
from app.ports.ticket_usage import TicketUsageRepository
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from tests.fakes_usage_api import (
    InMemoryApiReadTokenRepository,
    InMemoryTicketUsageRepository,
    UsageMessage,
)

T0 = datetime(2026, 9, 1, 12, tzinfo=UTC)


@dataclass
class Seed:
    usage: TicketUsageRepository
    tokens: ApiReadTokenRepository
    proteus: uuid.UUID
    seller: uuid.UUID
    conv_a: uuid.UUID
    conv_b: uuid.UUID
    user: uuid.UUID


def _plan(ids: dict[str, uuid.UUID]) -> list[tuple[uuid.UUID, uuid.UUID, str | None, list]]:
    """(conversa, workspace, ticket, mensagens)."""

    def msg(conv: uuid.UUID, role: str, minutes: int, **kw: object) -> UsageMessage:
        return UsageMessage(conv, role, T0 + timedelta(minutes=minutes), **kw)  # type: ignore[arg-type]

    a, b, none, blank = ids["conv_a"], ids["conv_b"], ids["conv_none"], ids["conv_blank"]
    return [
        (
            a,
            ids["proteus"],
            "123",
            [
                msg(a, "user", 0),
                msg(
                    a,
                    "assistant",
                    1,
                    model="sonnet",
                    prompt_tokens=100,
                    completion_tokens=10,
                    cache_read_tokens=60,
                    cache_write_tokens=5,
                    cost_usd=0.5,
                ),
                msg(
                    a,
                    "assistant",
                    2,
                    model="sonnet",
                    prompt_tokens=50,
                    completion_tokens=5,
                    cost_usd=0.25,
                ),
                msg(a, "user", 3),
                msg(
                    a,
                    "assistant",
                    4,
                    model="haiku",
                    prompt_tokens=20,
                    completion_tokens=2,
                    cache_read_tokens=1,
                    cost_usd=0.01,
                ),
                # Fora do período pedido nos testes (fim exclusivo em T0 + 60min).
                msg(a, "assistant", 60, model="sonnet", prompt_tokens=999, cost_usd=9.0),
            ],
        ),
        (
            b,
            ids["seller"],
            "777",
            [
                msg(b, "user", 5),
                msg(b, "assistant", 6, model="opus", prompt_tokens=7, cost_usd=1.0),
            ],
        ),
        # Sem ticket (nulo e em branco): nunca entram.
        (none, ids["proteus"], None, [msg(none, "user", 1)]),
        (blank, ids["proteus"], "  ", [msg(blank, "user", 1)]),
    ]


def _seed_fake(ids: dict[str, uuid.UUID]) -> InMemoryTicketUsageRepository:
    repo = InMemoryTicketUsageRepository()
    repo.workspaces = {ids["proteus"]: "PROTEUS", ids["seller"]: "SELLER"}
    for conv_id, ws_id, ticket, msgs in _plan(ids):
        repo.add_conversation(conv_id, ws_id, ticket, *msgs)
    return repo


async def _seed_sql(
    ids: dict[str, uuid.UUID],
) -> AsyncGenerator[tuple[TicketUsageRepository, ApiReadTokenRepository]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        sandbox = Sandbox(id=uuid.uuid4(), name="sb", host="sb", session_port=8080)
        session.add_all([sandbox, UserORM(id=ids["user"], email="a@linx.com", hashed_password="x")])
        await session.flush()
        session.add_all(
            [
                Workspace(id=ids["proteus"], slug="proteus", name="PROTEUS", sandbox_id=sandbox.id),
                Workspace(id=ids["seller"], slug="seller", name="SELLER", sandbox_id=sandbox.id),
            ]
        )
        await session.flush()
        for conv_id, ws_id, ticket, msgs in _plan(ids):
            session.add(
                Conversation(
                    id=conv_id,
                    user_id=ids["user"],
                    workspace_id=ws_id,
                    title="t",
                    ticket_number=ticket,
                )
            )
            await session.flush()
            for m in msgs:
                session.add(
                    Message(
                        id=uuid.uuid4(),
                        conversation_id=conv_id,
                        role=m.role,
                        content="x",
                        model_used=m.model,
                        prompt_tokens=m.prompt_tokens,
                        completion_tokens=m.completion_tokens,
                        cache_read_tokens=m.cache_read_tokens,
                        cache_write_tokens=m.cache_write_tokens,
                        cost_usd=m.cost_usd,
                        created_at=m.created_at,
                    )
                )
        await session.commit()
        yield SQLAlchemyTicketUsageRepository(session), SQLAlchemyApiReadTokenRepository(session)
    await engine.dispose()


@pytest_asyncio.fixture(params=["fake", "sqlalchemy"])
async def seed(request: pytest.FixtureRequest) -> AsyncGenerator[Seed]:
    keys = ("proteus", "seller", "conv_a", "conv_b", "conv_none", "conv_blank", "user")
    ids = {k: uuid.uuid4() for k in keys}
    named = {k: ids[k] for k in ("proteus", "seller", "conv_a", "conv_b", "user")}
    if request.param == "fake":
        yield Seed(usage=_seed_fake(ids), tokens=InMemoryApiReadTokenRepository(), **named)
        return
    async for usage, tokens in _seed_sql(ids):
        yield Seed(usage=usage, tokens=tokens, **named)


async def test_workspace_names_only_existing(seed: Seed) -> None:
    names = await seed.usage.workspace_names([seed.proteus, uuid.uuid4()])
    assert names == {seed.proteus: "PROTEUS"}
    assert await seed.usage.workspace_names([]) == {}


async def test_ticket_slices_grouped_by_conversation_and_model(seed: Seed) -> None:
    slices = await seed.usage.list_ticket_slices([seed.proteus], T0, T0 + timedelta(minutes=60))
    by_model = {s.model: s for s in slices}
    assert set(by_model) == {None, "sonnet", "haiku"}
    assert all(s.conversation_id == seed.conv_a and s.ticket_number == "123" for s in slices)
    assert all(s.workspace_id == seed.proteus for s in slices)
    user_part = by_model[None]
    assert (user_part.questions, user_part.cost_usd, user_part.prompt_tokens) == (2, 0.0, 0)
    assert user_part.first_at == T0
    assert user_part.last_at == T0 + timedelta(minutes=3)
    sonnet = by_model["sonnet"]
    assert (
        sonnet.questions,
        sonnet.prompt_tokens,
        sonnet.completion_tokens,
        sonnet.cache_read_tokens,
        sonnet.cache_write_tokens,
    ) == (0, 150, 15, 60, 5)
    assert sonnet.cost_usd == pytest.approx(0.75)
    assert (sonnet.first_at, sonnet.last_at) == (
        T0 + timedelta(minutes=1),
        T0 + timedelta(minutes=2),
    )
    haiku = by_model["haiku"]
    assert (haiku.cache_read_tokens, haiku.cache_write_tokens) == (1, 0)


async def test_ticket_slices_respect_workspace_filter_and_empty_list(seed: Seed) -> None:
    end = T0 + timedelta(days=1)
    seller = await seed.usage.list_ticket_slices([seed.seller], T0, end)
    assert [(s.ticket_number, s.model) for s in sorted(seller, key=lambda s: str(s.model))] == [
        ("777", None),
        ("777", "opus"),
    ]
    assert await seed.usage.list_ticket_slices([], T0, end) == []


def _token(token_hash: str, at: datetime, ws: tuple[uuid.UUID, ...]) -> ApiReadToken:
    return ApiReadToken(uuid.uuid4(), "Copiloto", token_hash, ws, None, at)


async def test_token_add_get_list_revoke_touch(seed: Seed) -> None:
    first = await seed.tokens.add(_token("a" * 64, T0, (seed.proteus, seed.seller)))
    second = await seed.tokens.add(_token("b" * 64, T0 + timedelta(hours=1), (seed.seller,)))
    assert first.workspace_ids == (seed.proteus, seed.seller)
    assert [t.id for t in await seed.tokens.list_all()] == [second.id, first.id]

    found = await seed.tokens.get_by_hash("a" * 64)
    assert found is not None and found.id == first.id and found.last_used_at is None
    assert await seed.tokens.get_by_hash("c" * 64) is None

    await seed.tokens.touch(first.id, T0 + timedelta(minutes=5))
    touched = await seed.tokens.get_by_hash("a" * 64)
    assert touched is not None and touched.last_used_at == T0 + timedelta(minutes=5)

    revoked = await seed.tokens.revoke(first.id, T0 + timedelta(days=1))
    assert revoked is not None and revoked.revoked_at == T0 + timedelta(days=1)
    # Revogar de novo mantém a primeira data.
    again = await seed.tokens.revoke(first.id, T0 + timedelta(days=2))
    assert again is not None and again.revoked_at == T0 + timedelta(days=1)
    assert await seed.tokens.revoke(uuid.uuid4(), T0) is None
