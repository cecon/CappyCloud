"""Faixa de custo da conversa contra a média do workspace."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from app.adapters.primary.http import conversation_cost_level as mod
from app.adapters.primary.http.conversation_cost_level import cost_level


@pytest.mark.parametrize(
    ("cost", "level"),
    [
        (0.5, "low"),
        (0.8, "medium"),
        (1.0, "medium"),
        (1.2, "medium"),
        (1.3, "high"),
        (2.0, "alert"),
    ],
)
def test_cost_level_bands_around_the_average(cost: float, level: str) -> None:
    assert cost_level(cost, 1.0) == level


def test_cost_level_needs_cost_and_average() -> None:
    assert cost_level(0.0, 1.0) is None
    assert cost_level(1.0, None) is None
    assert cost_level(1.0, 0.0) is None


class _Session:
    """Devolve o workspace e, em ordem, as linhas (count, avg) de cada média."""

    def __init__(self, workspace: Any, averages: list[tuple[int, float | None]]) -> None:
        self.workspace = workspace
        self.averages = list(averages)
        self.calls: list[dict] = []

    async def execute(self, _sql: Any, params: dict) -> Any:
        self.calls.append(params)
        if "id" in params:
            return SimpleNamespace(scalar_one_or_none=lambda: self.workspace)
        row = self.averages.pop(0)
        return SimpleNamespace(one=lambda: row)


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    mod._cache.clear()


async def test_average_uses_the_workspace_when_it_has_enough_conversations() -> None:
    ws = uuid.uuid4()
    session = _Session(ws, [(40, 1.35)])
    assert await mod.average_conversation_cost(session, uuid.uuid4()) == 1.35  # type: ignore[arg-type]
    assert session.calls[1]["workspace_id"] == str(ws)
    # Segunda chamada vem do cache, sem consulta de média.
    assert await mod.average_conversation_cost(session, uuid.uuid4()) == 1.35  # type: ignore[arg-type]
    assert len(session.calls) == 3


async def test_average_falls_back_to_all_workspaces_when_few_conversations() -> None:
    session = _Session(uuid.uuid4(), [(3, 9.0), (900, 1.2)])
    assert await mod.average_conversation_cost(session, uuid.uuid4()) == 1.2  # type: ignore[arg-type]
    assert session.calls[-1]["workspace_id"] is None
