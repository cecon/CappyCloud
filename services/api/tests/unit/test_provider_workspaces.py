"""Provider de IA restrito a workspaces: regra, filtro de modelos e validação."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import app.infrastructure.orm_models  # noqa: F401  (registra Conversation para o mapper)
import pytest
from app.adapters.primary.http.admin_ai_catalog_helpers import valid_workspace_ids
from app.adapters.secondary.persistence.sqlalchemy_ai_model_access_policy import (
    keep_workspace_models,
)
from app.domain.value_objects import provider_allows_workspace
from fastapi import HTTPException

WS_A = uuid.uuid4()
WS_B = uuid.uuid4()


class TestProviderAllowsWorkspace:
    def test_empty_list_allows_everything(self) -> None:
        assert provider_allows_workspace([], WS_A)
        assert provider_allows_workspace(None, None)

    def test_restricted_provider_allows_only_listed_workspaces(self) -> None:
        assert provider_allows_workspace([str(WS_A)], WS_A)
        assert provider_allows_workspace([str(WS_A)], str(WS_A))
        assert not provider_allows_workspace([str(WS_A)], WS_B)

    def test_restricted_provider_blocks_conversation_without_workspace(self) -> None:
        assert not provider_allows_workspace([str(WS_A)], None)


class TestKeepWorkspaceModels:
    def test_filters_rows_by_provider_workspaces(self) -> None:
        free = SimpleNamespace(model_id="free")
        azure = SimpleNamespace(model_id="azure")
        rows: list[tuple[Any, list | None]] = [(free, []), (azure, [str(WS_A)])]

        assert keep_workspace_models(rows, WS_A) == [free, azure]
        assert keep_workspace_models(rows, WS_B) == [free]
        assert keep_workspace_models(rows, None) == [free]


class _Result:
    def __init__(self, ids: list[uuid.UUID]) -> None:
        self._ids = ids

    def scalars(self) -> list[uuid.UUID]:
        return self._ids


class _Session:
    def __init__(self, existing: list[uuid.UUID]) -> None:
        self.existing = existing

    async def execute(self, _stmt: object) -> _Result:
        return _Result(self.existing)


class TestValidWorkspaceIds:
    async def test_empty_list_skips_lookup(self) -> None:
        assert await valid_workspace_ids(_Session([]), []) == []  # type: ignore[arg-type]

    async def test_dedupes_and_returns_text_ids(self) -> None:
        session = _Session([WS_A, WS_B])
        result = await valid_workspace_ids(session, [WS_A, WS_B, WS_A])  # type: ignore[arg-type]
        assert result == [str(WS_A), str(WS_B)]

    async def test_unknown_workspace_is_rejected(self) -> None:
        with pytest.raises(HTTPException) as exc:
            await valid_workspace_ids(_Session([WS_A]), [WS_A, WS_B])  # type: ignore[arg-type]
        assert exc.value.status_code == 422
        assert str(WS_B) in str(exc.value.detail)
