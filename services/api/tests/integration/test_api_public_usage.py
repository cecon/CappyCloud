"""Integração HTTP - /api/admin/api-tokens e /api/public/usage/tickets."""

from __future__ import annotations

import codecs
import csv
import io
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import pytest
from app.adapters.primary.http.admin_api_tokens import get_api_read_token_repo
from app.adapters.primary.http.admin_reports import get_usd_brl_rates, get_workspace_report_repo
from app.adapters.primary.http.public_usage import get_ticket_usage_repo
from app.domain.entities import UserRole
from app.main import app as fastapi_app
from app.ports.workspace_report import ReportWorkspace
from httpx import AsyncClient

from tests.conftest import InMemoryUserRepository
from tests.fakes_reports import FakeUsdBrlRateProvider, InMemoryWorkspaceReportRepository
from tests.fakes_usage_api import (
    InMemoryApiReadTokenRepository,
    InMemoryTicketUsageRepository,
    UsageMessage,
)
from tests.fakes_workspace_admin import InMemoryWorkspaceAdminRepository
from tests.integration.conftest import seed_user

PROTEUS = ReportWorkspace(uuid.uuid4(), "proteus", "PROTEUS")
SELLER = ReportWorkspace(uuid.uuid4(), "seller", "SELLER")
# 2026-09-01 12:00 em São Paulo.
T0 = datetime(2026, 9, 1, 15, tzinfo=UTC)
PERIOD = {"from": "2026-09-01", "to": "2026-09-30"}
URL = "/api/public/usage/tickets"


@dataclass
class Env:
    tokens: InMemoryApiReadTokenRepository
    usage: InMemoryTicketUsageRepository


@pytest.fixture
def env() -> AsyncGenerator[Env]:
    reports = InMemoryWorkspaceReportRepository()
    reports.add_workspace(PROTEUS)
    reports.add_workspace(SELLER)
    usage = InMemoryTicketUsageRepository()
    usage.workspaces = {PROTEUS.id: "PROTEUS", SELLER.id: "SELLER"}
    for idx in range(3):
        conv = uuid.uuid4()
        usage.add_conversation(
            conv,
            PROTEUS.id,
            str(10 + idx),
            UsageMessage(conv, "user", T0 + timedelta(days=idx)),
            UsageMessage(
                conv,
                "assistant",
                T0 + timedelta(days=idx, minutes=2),
                "claude-sonnet-4-5",
                prompt_tokens=1000,
                completion_tokens=100,
                cache_read_tokens=800,
                cache_write_tokens=50,
                cost_usd=0.123456,
            ),
        )
    conv = uuid.uuid4()
    usage.add_conversation(
        conv, SELLER.id, "99", UsageMessage(conv, "assistant", T0, "opus", cost_usd=2.0)
    )
    tokens = InMemoryApiReadTokenRepository()
    overrides = {
        get_workspace_report_repo: lambda: reports,
        get_usd_brl_rates: lambda: FakeUsdBrlRateProvider({date(2026, 9, 30): 5.0}),
        get_api_read_token_repo: lambda: tokens,
        get_ticket_usage_repo: lambda: usage,
    }
    fastapi_app.dependency_overrides.update(overrides)
    yield Env(tokens=tokens, usage=usage)
    for dep in overrides:
        fastapi_app.dependency_overrides.pop(dep, None)


async def _admin(client: AsyncClient, users: InMemoryUserRepository, **kw: object) -> dict:
    email = f"admin-{uuid.uuid4().hex[:6]}@test.com"
    await seed_user(users, email, **kw)  # type: ignore[arg-type]
    login = await client.post(
        "/api/auth/login", data={"username": email, "password": "password123"}
    )
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


async def _create(client: AsyncClient, headers: dict, *ws: uuid.UUID) -> dict:
    res = await client.post(
        "/api/admin/api-tokens",
        headers=headers,
        json={"name": "Copiloto", "workspace_ids": [str(w) for w in ws]},
    )
    assert res.status_code == 201, res.text
    return res.json()


async def test_admin_creates_lists_and_revokes_token(
    client: AsyncClient, user_repo: InMemoryUserRepository, env: Env
) -> None:
    headers = await _admin(client, user_repo, role=UserRole.ADMIN, is_super_admin=True)
    created = await _create(client, headers, PROTEUS.id)
    assert created["token"].startswith("cappy_read_")
    assert created["workspace_ids"] == [str(PROTEUS.id)]

    listed = await client.get("/api/admin/api-tokens", headers=headers)
    assert listed.status_code == 200
    assert [t["id"] for t in listed.json()] == [created["id"]]
    assert "token" not in listed.json()[0] and "token_hash" not in listed.json()[0]

    revoked = await client.post(f"/api/admin/api-tokens/{created['id']}/revoke", headers=headers)
    assert revoked.status_code == 200 and revoked.json()["revoked_at"] is not None
    missing = await client.post(f"/api/admin/api-tokens/{uuid.uuid4()}/revoke", headers=headers)
    assert missing.status_code == 404


async def test_admin_token_validation_errors(
    client: AsyncClient, user_repo: InMemoryUserRepository, env: Env
) -> None:
    headers = await _admin(client, user_repo, role=UserRole.ADMIN, is_super_admin=True)
    empty = await client.post(
        "/api/admin/api-tokens", headers=headers, json={"name": "x", "workspace_ids": []}
    )
    assert empty.status_code == 422
    unknown = await client.post(
        "/api/admin/api-tokens",
        headers=headers,
        json={"name": "x", "workspace_ids": [str(uuid.uuid4())]},
    )
    assert unknown.status_code == 404


async def test_admin_global_not_super_only_grants_visible_workspaces(
    client: AsyncClient, user_repo: InMemoryUserRepository, env: Env
) -> None:
    headers = await _admin(client, user_repo, role=UserRole.ADMIN)
    res = await client.post(
        "/api/admin/api-tokens",
        headers=headers,
        json={"name": "x", "workspace_ids": [str(PROTEUS.id)]},
    )
    assert res.status_code == 403


async def test_token_admin_requires_global_admin(
    client: AsyncClient,
    user_repo: InMemoryUserRepository,
    workspace_admin_repo: InMemoryWorkspaceAdminRepository,
    env: Env,
) -> None:
    email = "ws-admin@test.com"
    user = await seed_user(user_repo, email)
    workspace_admin_repo.add(user.id, PROTEUS.id, admin=True)
    login = await client.post(
        "/api/auth/login", data={"username": email, "password": "password123"}
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert (await client.get("/api/admin/api-tokens", headers=headers)).status_code == 403
    plain = await _admin(client, user_repo)
    assert (await client.get("/api/admin/api-tokens", headers=plain)).status_code == 403
    assert (await client.get("/api/admin/api-tokens")).status_code == 401


async def _read_token(client: AsyncClient, users: InMemoryUserRepository, *ws: uuid.UUID) -> dict:
    headers = await _admin(client, users, role=UserRole.ADMIN, is_super_admin=True)
    created = await _create(client, headers, *ws)
    return {"Authorization": f"Bearer {created['token']}", "_id": created["id"], "_admin": headers}


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer "},
        {"Authorization": "Bearer cappy_read_errado"},
        {"Authorization": "Basic abc"},
    ],
)
async def test_usage_rejects_missing_or_wrong_token(
    client: AsyncClient, env: Env, headers: dict
) -> None:
    res = await client.get(URL, headers=headers, params=PERIOD)
    assert res.status_code == 401
    assert res.headers["www-authenticate"] == "Bearer"


async def test_usage_rejects_revoked_token(
    client: AsyncClient, user_repo: InMemoryUserRepository, env: Env
) -> None:
    token = await _read_token(client, user_repo, PROTEUS.id)
    await client.post(f"/api/admin/api-tokens/{token['_id']}/revoke", headers=token["_admin"])
    res = await client.get(URL, headers={"Authorization": token["Authorization"]}, params=PERIOD)
    assert res.status_code == 401


async def test_usage_json_scope_aggregation_and_last_used(
    client: AsyncClient, user_repo: InMemoryUserRepository, env: Env
) -> None:
    token = await _read_token(client, user_repo, PROTEUS.id)
    auth = {"Authorization": token["Authorization"]}
    res = await client.get(URL, headers=auth, params=PERIOD)
    assert res.status_code == 200, res.text
    body = res.json()
    assert (body["total"], body["page"], body["page_size"], body["has_next"]) == (3, 1, 100, False)
    assert body["filters"] == {
        "workspace_id": None,
        "start": "2026-09-01",
        "end": "2026-09-30",
        "timezone": "America/Sao_Paulo",
    }
    assert body["brl"] == {"rate": 5.0, "quoted_on": "2026-09-30", "source": "PTAX fake"}
    first = body["items"][0]
    assert first == {
        "ticket_number": "10",
        "workspace_id": str(PROTEUS.id),
        "workspace_name": "PROTEUS",
        "models": ["claude-sonnet-4-5"],
        "first_activity_at": "2026-09-01T12:00:00-03:00",
        "last_activity_at": "2026-09-01T12:02:00-03:00",
        "conversations": 1,
        "questions": 1,
        "prompt_tokens": 1000,
        "completion_tokens": 100,
        "cache_read_tokens": 800,
        "cache_write_tokens": 50,
        "cost_usd": 0.123456,
        "cost_brl": 0.62,
    }
    # SELLER não está no token.
    assert {i["workspace_name"] for i in body["items"]} == {"PROTEUS"}
    assert env.tokens.tokens[uuid.UUID(token["_id"])].last_used_at is not None

    denied = await client.get(URL, headers=auth, params={**PERIOD, "workspace_id": str(SELLER.id)})
    assert denied.status_code == 403
    allowed = await client.get(
        URL, headers=auth, params={**PERIOD, "workspace_id": str(PROTEUS.id)}
    )
    assert allowed.status_code == 200 and allowed.json()["total"] == 3


async def test_usage_pagination_and_limits(
    client: AsyncClient, user_repo: InMemoryUserRepository, env: Env
) -> None:
    token = await _read_token(client, user_repo, PROTEUS.id, SELLER.id)
    auth = {"Authorization": token["Authorization"]}
    page1 = (await client.get(URL, headers=auth, params={**PERIOD, "page_size": 3})).json()
    page2 = (
        await client.get(URL, headers=auth, params={**PERIOD, "page_size": 3, "page": 2})
    ).json()
    assert (page1["total"], page1["has_next"], len(page1["items"])) == (4, True, 3)
    assert (page2["has_next"], [i["ticket_number"] for i in page2["items"]]) == (False, ["99"])
    for bad in ({"page_size": 1001}, {"page_size": 0}, {"page": 0}):
        assert (await client.get(URL, headers=auth, params={**PERIOD, **bad})).status_code == 422
    ok = await client.get(URL, headers=auth, params={**PERIOD, "page_size": 1000})
    assert ok.status_code == 200
    too_long = await client.get(
        URL, headers=auth, params={"from": "2025-01-01", "to": "2026-09-30"}
    )
    assert too_long.status_code == 422


async def test_usage_csv_streams_all_rows_with_bom(
    client: AsyncClient, user_repo: InMemoryUserRepository, env: Env
) -> None:
    token = await _read_token(client, user_repo, PROTEUS.id, SELLER.id)
    res = await client.get(
        URL,
        headers={"Authorization": token["Authorization"]},
        params={**PERIOD, "format": "csv", "page_size": 1},
    )
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/csv")
    assert "uso-por-ticket-2026-09-01-2026-09-30.csv" in res.headers["content-disposition"]
    assert res.content.startswith(codecs.BOM_UTF8)
    rows = list(csv.reader(io.StringIO(res.content.decode("utf-8-sig")), delimiter=";"))
    assert rows[0][:3] == ["ticket_number", "workspace_id", "workspace_name"]
    # page_size é ignorado no CSV: vêm todas as linhas.
    assert [r[0] for r in rows[1:]] == ["10", "11", "12", "99"]
    assert rows[1][3] == "claude-sonnet-4-5"
    assert rows[1][-2:] == ["0.123456", "0.62"]
    assert rows[4][-2:] == ["2.000000", "10.00"]


async def test_usage_csv_does_not_emit_formulas(
    client: AsyncClient, user_repo: InMemoryUserRepository, env: Env
) -> None:
    conv = uuid.uuid4()
    env.usage.add_conversation(
        conv, SELLER.id, "=HYPERLINK(1)", UsageMessage(conv, "user", T0 + timedelta(hours=1))
    )
    token = await _read_token(client, user_repo, SELLER.id)
    res = await client.get(
        URL, headers={"Authorization": token["Authorization"]}, params={**PERIOD, "format": "csv"}
    )
    rows = list(csv.reader(io.StringIO(res.content.decode("utf-8-sig")), delimiter=";"))
    assert [r[0] for r in rows[1:]] == ["99", "'=HYPERLINK(1)"]
