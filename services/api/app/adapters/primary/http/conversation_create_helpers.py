"""Apoio à criação de conversas: modelo de IA e conversas por workspace."""

from __future__ import annotations

import uuid

from fastapi import BackgroundTasks, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.adapters.primary.http.conversation_sandbox_guard import ensure_sandbox_ready_for_chat
from app.adapters.primary.http.conversation_zendesk_tag import schedule_ticket_tag
from app.adapters.secondary.persistence.sqlalchemy_ai_model_access_policy import (
    SQLAlchemyAiModelAccessPolicy,
)
from app.application.use_cases.conversations import CreateConversation
from app.domain.entities import Conversation, User, UserRole
from app.domain.value_objects import is_claude_cli_model, normalize_ticket_number
from app.infrastructure.orm_models_workspaces import (
    UserWorkspaceAccess,
    Workspace,
    WorkspaceRepository,
)
from app.ports.ticket_tags import TicketTagger
from app.schemas import ConversationCreate, ConversationOut


async def resolve_ai_model_id(
    session: AsyncSession,
    current: User,
    model_id: str | None,
    workspace_id: uuid.UUID | None = None,
) -> uuid.UUID | None:
    """Valida o modelo pedido contra o acesso do utilizador e devolve o id ativo.

    Modelo do Claude CLI não está no catálogo: a conversa fica sem ``ai_model_id``
    e o envio valida contra o runtime da sandbox.
    """
    if not model_id or is_claude_cli_model(model_id):
        return None
    try:
        # ``model_id`` é o id da linha (seletor do chat) ou o nome do modelo.
        return await SQLAlchemyAiModelAccessPolicy(session).resolve_model_uuid_for_user(
            current.id, current.role, model_id, workspace_id
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


async def create_workspace_conversation(
    session: AsyncSession,
    current: User,
    uc: CreateConversation,
    body: ConversationCreate,
    background: BackgroundTasks | None = None,
    tagger: TicketTagger | None = None,
) -> Conversation:
    """Conversa num workspace: abre todos os repositórios dele, na sandbox dele.

    Com o número do chamado e o Zendesk configurado, agenda a tag no chamado.
    """
    ws = (
        await session.execute(
            select(Workspace)
            .where(Workspace.id == body.workspace_id)
            .options(
                selectinload(Workspace.repositories).selectinload(WorkspaceRepository.repository)
            )
        )
    ).scalar_one_or_none()
    if ws is None or not ws.active:
        raise HTTPException(status_code=404, detail="Workspace não encontrado.")
    if current.role is not UserRole.ADMIN:
        granted = await session.execute(
            select(UserWorkspaceAccess.id).where(
                UserWorkspaceAccess.user_id == current.id,
                UserWorkspaceAccess.workspace_id == ws.id,
            )
        )
        if granted.scalar_one_or_none() is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Sem acesso a este workspace."
            )
    if not ws.repositories:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Workspace sem repositórios."
        )
    if ws.sync_status != "synced":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Workspace ainda não foi sincronizado no sandbox. Tente em instantes.",
        )

    try:
        ticket_number = normalize_ticket_number(body.ticket_number)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if ws.require_ticket and not ticket_number:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Informe o número do chamado para abrir a conversa neste workspace.",
        )

    await ensure_sandbox_ready_for_chat(session, ws.sandbox_id)
    ai_model_id = await resolve_ai_model_id(session, current, body.model_id, ws.id)
    repos = [
        {
            "slug": link.repository.slug,
            "alias": link.alias,
            "base_branch": link.base_branch or link.repository.default_branch,
            "read_only": link.read_only,
        }
        for link in ws.repositories
    ]
    conv = await uc.execute(
        current.id,
        title=body.title,
        sandbox_id=ws.sandbox_id,
        ai_model_id=ai_model_id,
        repos=repos,
        workspace_id=ws.id,
        workspace_slug=ws.slug,
        ticket_number=ticket_number,
    )
    schedule_ticket_tag(background, tagger, ws, ticket_number)
    return conv


def conversation_out(conv: Conversation) -> ConversationOut:
    return ConversationOut(
        id=conv.id,
        title=conv.title,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        sandbox_id=conv.sandbox_id,
        ai_model_id=conv.ai_model_id,
        repos=conv.repos,
        session_root=conv.session_root,
        workspace_id=conv.workspace_id,
        permission_mode=conv.permission_mode,
        ticket_number=conv.ticket_number,
    )
