"""Tokens de leitura da API pública: criação, escopo, revogação e autenticação."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from app.application.use_cases.api_read_tokens import (
    MAX_WORKSPACES_PER_TOKEN,
    NAME_MAX_CHARS,
    TOKEN_PREFIX,
    ApiReadTokenNotFoundError,
    AuthenticateApiReadToken,
    CreateApiReadToken,
    InvalidApiReadTokenError,
    InvalidApiReadTokenInputError,
    ListApiReadTokens,
    RevokeApiReadToken,
    hash_token,
)
from app.application.use_cases.workspace_report import (
    ReportViewer,
    WorkspaceReportAccessDeniedError,
    WorkspaceReportNotFoundError,
)
from app.ports.workspace_report import ReportWorkspace

from tests.fakes_reports import InMemoryWorkspaceReportRepository
from tests.fakes_usage_api import InMemoryApiReadTokenRepository

NOW = datetime(2026, 12, 17, 12, tzinfo=UTC)
PROTEUS = ReportWorkspace(uuid.uuid4(), "proteus", "PROTEUS")
SELLER = ReportWorkspace(uuid.uuid4(), "seller", "SELLER")
SUPER = ReportViewer(user_id=uuid.uuid4(), is_super_admin=True)


def _reports() -> InMemoryWorkspaceReportRepository:
    repo = InMemoryWorkspaceReportRepository()
    repo.add_workspace(PROTEUS)
    repo.add_workspace(SELLER)
    return repo


async def test_create_returns_plain_once_and_stores_only_hash() -> None:
    tokens = InMemoryApiReadTokenRepository()
    created = await CreateApiReadToken(tokens, _reports()).execute(
        SUPER,
        name="  Copiloto   Zendesk ",
        workspace_ids=[PROTEUS.id, PROTEUS.id, SELLER.id],
        now=NOW,
    )
    assert created.plain_token.startswith(TOKEN_PREFIX)
    assert len(created.plain_token) > len(TOKEN_PREFIX) + 30
    stored = tokens.tokens[created.token.id]
    assert stored.token_hash == hashlib.sha256(created.plain_token.encode()).hexdigest()
    assert created.plain_token not in repr(stored)
    assert stored.name == "Copiloto Zendesk"
    assert stored.workspace_ids == (PROTEUS.id, SELLER.id)
    assert (stored.created_by, stored.created_at, stored.revoked_at) == (SUPER.user_id, NOW, None)


async def test_two_tokens_are_different() -> None:
    tokens = InMemoryApiReadTokenRepository()
    uc = CreateApiReadToken(tokens, _reports())
    a = await uc.execute(SUPER, name="a", workspace_ids=[PROTEUS.id], now=NOW)
    b = await uc.execute(SUPER, name="b", workspace_ids=[PROTEUS.id], now=NOW)
    assert a.plain_token != b.plain_token


@pytest.mark.parametrize(
    ("name", "ids"),
    [
        ("   ", [PROTEUS.id]),
        ("x" * (NAME_MAX_CHARS + 1), [PROTEUS.id]),
        ("ok", []),
        ("ok", [uuid.uuid4() for _ in range(MAX_WORKSPACES_PER_TOKEN + 1)]),
    ],
)
async def test_create_rejects_bad_input(name: str, ids: list[uuid.UUID]) -> None:
    with pytest.raises(InvalidApiReadTokenInputError):
        await CreateApiReadToken(InMemoryApiReadTokenRepository(), _reports()).execute(
            SUPER, name=name, workspace_ids=ids, now=NOW
        )


async def test_create_accepts_name_at_limit() -> None:
    created = await CreateApiReadToken(InMemoryApiReadTokenRepository(), _reports()).execute(
        SUPER, name="x" * NAME_MAX_CHARS, workspace_ids=[PROTEUS.id], now=NOW
    )
    assert len(created.token.name) == NAME_MAX_CHARS


async def test_admin_cannot_grant_workspace_he_does_not_see() -> None:
    reports = _reports()
    viewer = ReportViewer(user_id=uuid.uuid4(), is_super_admin=False)
    reports.grant(viewer.user_id, SELLER.id)
    tokens = InMemoryApiReadTokenRepository()
    uc = CreateApiReadToken(tokens, reports)
    with pytest.raises(WorkspaceReportAccessDeniedError):
        await uc.execute(viewer, name="x", workspace_ids=[SELLER.id, PROTEUS.id], now=NOW)
    with pytest.raises(WorkspaceReportNotFoundError):
        await uc.execute(viewer, name="x", workspace_ids=[uuid.uuid4()], now=NOW)
    assert tokens.tokens == {}
    ok = await uc.execute(viewer, name="x", workspace_ids=[SELLER.id], now=NOW)
    assert ok.token.workspace_ids == (SELLER.id,)


async def test_list_and_revoke() -> None:
    tokens = InMemoryApiReadTokenRepository()
    created = await CreateApiReadToken(tokens, _reports()).execute(
        SUPER, name="x", workspace_ids=[PROTEUS.id], now=NOW
    )
    revoked = await RevokeApiReadToken(tokens).execute(created.token.id, NOW + timedelta(hours=1))
    assert revoked.revoked_at == NOW + timedelta(hours=1)
    assert [t.id for t in await ListApiReadTokens(tokens).execute()] == [created.token.id]
    with pytest.raises(ApiReadTokenNotFoundError):
        await RevokeApiReadToken(tokens).execute(uuid.uuid4(), NOW)


async def test_authenticate_valid_token_touches_last_used() -> None:
    tokens = InMemoryApiReadTokenRepository()
    created = await CreateApiReadToken(tokens, _reports()).execute(
        SUPER, name="x", workspace_ids=[PROTEUS.id], now=NOW
    )
    later = NOW + timedelta(minutes=3)
    token = await AuthenticateApiReadToken(tokens).execute(f" {created.plain_token} ", later)
    assert token.id == created.token.id
    assert tokens.tokens[token.id].last_used_at == later


@pytest.mark.parametrize("plain", [None, "", "   ", "cappy_read_errado"])
async def test_authenticate_missing_or_wrong_token(plain: str | None) -> None:
    with pytest.raises(InvalidApiReadTokenError):
        await AuthenticateApiReadToken(InMemoryApiReadTokenRepository()).execute(plain, NOW)


async def test_authenticate_revoked_token_fails_and_is_not_touched() -> None:
    tokens = InMemoryApiReadTokenRepository()
    created = await CreateApiReadToken(tokens, _reports()).execute(
        SUPER, name="x", workspace_ids=[PROTEUS.id], now=NOW
    )
    await RevokeApiReadToken(tokens).execute(created.token.id, NOW)
    with pytest.raises(InvalidApiReadTokenError):
        await AuthenticateApiReadToken(tokens).execute(created.plain_token, NOW)
    assert tokens.tokens[created.token.id].last_used_at is None


def test_hash_token_is_sha256_hex() -> None:
    assert hash_token("abc") == hashlib.sha256(b"abc").hexdigest()
