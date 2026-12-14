"""Nível de custo da conversa em relação à média do workspace.

O custo no topo do chat fica verde abaixo da média, amarelo perto dela e vermelho
acima. Bem acima (``ALERT_FACTOR``), a tela mostra um aviso para o usuário abrir
uma conversa nova ou usar um modelo mais leve.
"""

from __future__ import annotations

import time
import uuid
from typing import Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

CostLevel = Literal["low", "medium", "high", "alert"]

# Faixa "perto da média": de 80% a 120% dela.
MEDIUM_FACTOR = 0.8
HIGH_FACTOR = 1.2
# Aviso na tela: a partir de 2x a média (perto do percentil 90 em produção, 12/2026).
ALERT_FACTOR = 2.0
# Com menos conversas que isso no workspace, a média vem de todos os workspaces.
MIN_CONVERSATIONS = 10
WINDOW_DAYS = 30
_CACHE_SECONDS = 600

_cache: dict[str, tuple[float, float | None]] = {}

_AVERAGE_SQL = text(
    """
    with c as (
      select cv.id, sum(m.cost_usd) as cost
      from conversations cv
      join messages m on m.conversation_id = cv.id
      where m.created_at > now() - make_interval(days => :days)
        and (cast(:workspace_id as uuid) is null or cv.workspace_id = cast(:workspace_id as uuid))
      group by cv.id
      having sum(m.cost_usd) > 0
    )
    select count(*), avg(cost) from c
    """
)


def cost_level(cost: float, average: float | None) -> CostLevel | None:
    """Faixa do custo em relação à média; ``None`` sem média ou sem custo."""
    if not average or average <= 0 or cost <= 0:
        return None
    ratio = cost / average
    if ratio >= ALERT_FACTOR:
        return "alert"
    if ratio > HIGH_FACTOR:
        return "high"
    if ratio >= MEDIUM_FACTOR:
        return "medium"
    return "low"


async def _average(session: AsyncSession, workspace_id: str | None) -> tuple[int, float | None]:
    row = (
        await session.execute(_AVERAGE_SQL, {"days": WINDOW_DAYS, "workspace_id": workspace_id})
    ).one()
    count = int(row[0] or 0)
    return count, (float(row[1]) if row[1] is not None else None)


async def average_conversation_cost(
    session: AsyncSession, conversation_id: uuid.UUID
) -> float | None:
    """Custo médio por conversa no workspace da conversa (últimos 30 dias)."""
    workspace = (
        await session.execute(
            text("select workspace_id from conversations where id = :id"),
            {"id": conversation_id},
        )
    ).scalar_one_or_none()
    key = str(workspace) if workspace else "*"
    cached = _cache.get(key)
    if cached and time.monotonic() - cached[0] < _CACHE_SECONDS:
        return cached[1]
    average: float | None = None
    if workspace:
        count, average = await _average(session, str(workspace))
        if count < MIN_CONVERSATIONS:
            average = None
    if average is None:
        _, average = await _average(session, None)
    _cache[key] = (time.monotonic(), average)
    return average
