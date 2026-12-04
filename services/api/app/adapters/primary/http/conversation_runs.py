"""Execução em andamento de uma conversa: saber se roda e reabrir o acompanhamento.

A task do agente roda em segundo plano e grava a resposta final sozinha. Quem
troca de conversa e volta usa estes endpoints para ver o andamento de novo, em
vez de mandar outra mensagem (que cancelaria a execução atual).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.primary.http.deps import (
    get_authenticated_user,
    get_db_session,
    get_stream_msg_uc,
)
from app.application.use_cases.conversations import StreamMessage
from app.domain.entities import User

router = APIRouter(prefix="/conversations", tags=["conversations"])

_ACTIVE_STATUSES = "('pending','running','paused')"


@router.get("/{conversation_id}/run")
async def get_conversation_run(
    conversation_id: uuid.UUID,
    current: Annotated[User, Depends(get_authenticated_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict:
    """Diz se a conversa tem uma execução do agente em andamento."""
    row = await db.execute(
        text(
            "SELECT c.id, EXISTS (SELECT 1 FROM agent_tasks t WHERE t.conversation_id = c.id"
            f" AND t.status IN {_ACTIVE_STATUSES}) AS active"
            " FROM conversations c WHERE c.id = :cid AND c.user_id = :uid"
        ),
        {"cid": str(conversation_id), "uid": str(current.id)},
    )
    found = row.first()
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversa não encontrada")
    return {"active": bool(found.active)}


@router.get("/{conversation_id}/run/stream")
async def stream_conversation_run(
    conversation_id: uuid.UUID,
    current: Annotated[User, Depends(get_authenticated_user)],
    uc: Annotated[StreamMessage, Depends(get_stream_msg_uc)],
    cursor: int = Query(default=0, ge=0, description="Último agent_event.id já visto"),
) -> StreamingResponse:
    """Eventos da execução ativa desde ``cursor``; termina junto com a execução."""
    try:
        stream = await uc.attach(conversation_id, current.id, cursor)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
