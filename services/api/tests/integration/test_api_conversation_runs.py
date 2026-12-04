"""Integration HTTP — /api/conversations/{id}/run (execução em andamento)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from app.adapters.primary.http.deps import get_db_session
from app.domain.entities import UserRole
from app.main import app
from httpx import AsyncClient

from tests.conftest import InMemoryUserRepository
from tests.integration.conftest import seed_user


class _Result:
    def __init__(self, row: object | None) -> None:
        self._row = row

    def first(self) -> object | None:
        return self._row


class _Db:
    def __init__(self, row: object | None) -> None:
        self.row = row
        self.params: dict | None = None

    async def execute(self, _sql: object, params: dict) -> _Result:
        self.params = params
        return _Result(self.row)


@pytest.fixture
async def auth_headers(client: AsyncClient, user_repo: InMemoryUserRepository) -> dict[str, str]:
    await seed_user(user_repo, "run@test.com", role=UserRole.USER)
    r = await client.post(
        "/api/auth/login", data={"username": "run@test.com", "password": "password123"}
    )
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def _get_run(client: AsyncClient, headers: dict[str, str], db: _Db) -> object:
    app.dependency_overrides[get_db_session] = lambda: db
    try:
        return await client.get(f"/api/conversations/{uuid.uuid4()}/run", headers=headers)
    finally:
        app.dependency_overrides.pop(get_db_session, None)


@pytest.mark.parametrize("active", [True, False])
async def test_run_reports_active_task(
    client: AsyncClient, auth_headers: dict[str, str], active: bool
) -> None:
    db = _Db(SimpleNamespace(active=active))
    r = await _get_run(client, auth_headers, db)
    assert r.status_code == 200  # type: ignore[attr-defined]
    assert r.json() == {"active": active}  # type: ignore[attr-defined]
    assert db.params is not None and "uid" in db.params


async def test_run_of_unknown_conversation_is_404(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    r = await _get_run(client, auth_headers, _Db(None))
    assert r.status_code == 404  # type: ignore[attr-defined]


async def test_run_stream_of_unknown_conversation_is_404(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    r = await client.get(f"/api/conversations/{uuid.uuid4()}/run/stream", headers=auth_headers)
    assert r.status_code == 404
