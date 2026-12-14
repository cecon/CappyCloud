"""HTTP adapter for conversation and messaging endpoints — thin glue only."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.primary.http.conversation_cost_level import (
    average_conversation_cost,
    cost_level,
)
from app.adapters.primary.http.conversation_create_helpers import (
    conversation_out,
    create_workspace_conversation,
    resolve_ai_model_id,
)
from app.adapters.primary.http.conversation_sandbox_guard import (
    ensure_sandbox_ready_for_chat,
    uses_claude_cli_model,
)
from app.adapters.primary.http.deps import (
    get_authenticated_user,
    get_conv_repo,
    get_create_conv_uc,
    get_db_session,
    get_list_convs_uc,
    get_list_msgs_uc,
    get_stream_msg_uc,
)
from app.adapters.primary.http.workspace_plan_mode import allowed_permission_mode
from app.adapters.secondary.persistence.sqlalchemy_user_access_repo import (
    SQLAlchemyUserRepositoryAccessRepository,
    SQLAlchemyUserSandboxAccessRepository,
)
from app.adapters.secondary.zendesk_client import get_ticket_tagger
from app.application.use_cases.conversations import (
    CreateConversation,
    ListConversations,
    ListMessages,
    StreamMessage,
)
from app.domain.entities import User, UserRole
from app.infrastructure.orm_models import Repository
from app.ports.repositories import ConversationRepository
from app.ports.ticket_tags import TicketTagger
from app.schemas import (
    ConversationCreate,
    ConversationOut,
    ConversationUsage,
    MessageOut,
    PayloadSizeBreakdownOut,
    SendMessageBody,
)

router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.get("", response_model=list[ConversationOut])
async def list_conversations(
    current: Annotated[User, Depends(get_authenticated_user)],
    uc: Annotated[ListConversations, Depends(get_list_convs_uc)],
    scope: str = Query(default="own", pattern="^(own|all)$"),
    archived: bool = Query(default=False, description="true = só as arquivadas"),
) -> list[ConversationOut]:
    include_all = current.role is UserRole.ADMIN and scope == "all"
    convs = await uc.execute(current.id, include_all=include_all, archived=archived)
    return [
        ConversationOut(
            id=c.id,
            user_id=c.user_id if include_all else None,
            user_email=c.user_email if include_all else None,
            title=c.title,
            created_at=c.created_at,
            updated_at=c.updated_at,
            sandbox_id=c.sandbox_id,
            ai_model_id=c.ai_model_id,
            repos=c.repos,
            session_root=c.session_root,
            workspace_id=c.workspace_id,
            permission_mode=c.permission_mode,
            archived_at=c.archived_at,
            ticket_number=c.ticket_number,
        )
        for c in convs
    ]


@router.post("", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
async def create_conversation(
    current: Annotated[User, Depends(get_authenticated_user)],
    uc: Annotated[CreateConversation, Depends(get_create_conv_uc)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    background: BackgroundTasks,
    tagger: Annotated[TicketTagger, Depends(get_ticket_tagger)],
    body: ConversationCreate | None = None,
) -> ConversationOut:
    b = body or ConversationCreate()
    if b.workspace_id:
        conv = await create_workspace_conversation(session, current, uc, b, background, tagger)
        return conversation_out(conv)

    repo_rows: list[Repository] = []
    if b.repos:
        slugs = [r.slug for r in b.repos]
        repo_rows = list(
            (await session.execute(select(Repository).where(Repository.slug.in_(slugs))))
            .scalars()
            .all()
        )
        found_slugs = {repo.slug for repo in repo_rows}
        missing_slugs = [slug for slug in slugs if slug not in found_slugs]
        if missing_slugs:
            names = ", ".join(missing_slugs)
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Repositórios não encontrados: {names}.",
            )

    resolved_sandbox_id = b.sandbox_id
    repo_sandbox_ids = {repo.sandbox_id for repo in repo_rows if repo.sandbox_id is not None}
    if resolved_sandbox_id is None and len(repo_sandbox_ids) > 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Repositórios pertencem a sandboxes diferentes.",
        )
    if resolved_sandbox_id is None and len(repo_sandbox_ids) == 1:
        resolved_sandbox_id = next(iter(repo_sandbox_ids))
    if resolved_sandbox_id is not None:
        mismatched_repos = [
            repo.slug for repo in repo_rows if repo.sandbox_id != resolved_sandbox_id
        ]
        if mismatched_repos:
            names = ", ".join(mismatched_repos)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Repositórios fora da sandbox selecionada: {names}.",
            )

    if current.role is not UserRole.ADMIN:
        if resolved_sandbox_id is not None:
            ok = await SQLAlchemyUserSandboxAccessRepository(session).has_access(
                current.id, resolved_sandbox_id
            )
            if not ok:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Sem acesso à sandbox solicitada.",
                )
        if b.repos:
            repo_ids = [r.id for r in repo_rows]
            if repo_ids:
                allowed = set(
                    await SQLAlchemyUserRepositoryAccessRepository(session).list_resources_for_user(
                        current.id
                    )
                )
                missing = [r for r in repo_rows if r.id not in allowed]
                if missing:
                    names = ", ".join(r.slug for r in missing)
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=f"Sem acesso aos repositórios: {names}.",
                    )

    if resolved_sandbox_id is not None:
        await ensure_sandbox_ready_for_chat(session, resolved_sandbox_id)

    ai_model_id = await resolve_ai_model_id(session, current, b.model_id)

    repos_dicts = [r.model_dump() for r in b.repos] if b.repos else []
    conv = await uc.execute(
        current.id,
        title=b.title,
        sandbox_id=resolved_sandbox_id,
        ai_model_id=ai_model_id,
        repos=repos_dicts,
    )
    return conversation_out(conv)


@router.get("/{conversation_id}/usage", response_model=ConversationUsage)
async def get_conversation_usage(
    conversation_id: uuid.UUID,
    current: Annotated[User, Depends(get_authenticated_user)],
    uc: Annotated[ListMessages, Depends(get_list_msgs_uc)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ConversationUsage:
    try:
        msgs = await uc.execute(conversation_id, current.id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    total_cost = round(sum(float(m.cost_usd) for m in msgs), 6)
    average = await average_conversation_cost(session, conversation_id)
    return ConversationUsage(
        total_prompt_tokens=sum(m.prompt_tokens for m in msgs),
        total_completion_tokens=sum(m.completion_tokens for m in msgs),
        total_cost_usd=total_cost,
        average_cost_usd=round(average, 6) if average else None,
        cost_level=cost_level(total_cost, average),
    )


@router.get("/{conversation_id}/messages", response_model=list[MessageOut])
async def list_messages(
    conversation_id: uuid.UUID,
    current: Annotated[User, Depends(get_authenticated_user)],
    uc: Annotated[ListMessages, Depends(get_list_msgs_uc)],
) -> list[MessageOut]:
    try:
        msgs = await uc.execute(conversation_id, current.id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return [
        MessageOut(
            id=m.id,
            role=m.role,
            content=m.content,
            created_at=m.created_at,
            model_used=m.model_used,
            prompt_tokens=m.prompt_tokens,
            completion_tokens=m.completion_tokens,
            cost_usd=float(m.cost_usd),
            plan_usage=m.plan_usage,
            payload_diagnostics=(
                PayloadSizeBreakdownOut.model_validate(m.payload_diagnostics)
                if m.payload_diagnostics
                else None
            ),
        )
        for m in msgs
    ]


@router.post("/{conversation_id}/messages/stream")
async def stream_message(
    conversation_id: uuid.UUID,
    body: SendMessageBody,
    current: Annotated[User, Depends(get_authenticated_user)],
    convs: Annotated[ConversationRepository, Depends(get_conv_repo)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    uc: Annotated[StreamMessage, Depends(get_stream_msg_uc)],
    cursor: int | None = Query(
        default=None,
        description="Último agent_event.id recebido (para reconexão)",
    ),
) -> StreamingResponse:
    try:
        if current.role is UserRole.ADMIN:
            conv = next(
                (item for item in await convs.list_all() if item.id == conversation_id),
                None,
            )
        else:
            conv = await convs.get(conversation_id, current.id)
        sandbox_id = conv.sandbox_id if conv else None
        if sandbox_id is not None:
            await ensure_sandbox_ready_for_chat(session, sandbox_id)
        runtime_model = await uses_claude_cli_model(session, sandbox_id, body.model_id)
        permission_mode = await allowed_permission_mode(
            session,
            conv.workspace_id if conv else None,
            body.permission_mode or (conv.permission_mode if conv else None),
        )

        stream = await uc.execute(
            conversation_id,
            current.id,
            body.content,
            user_role=current.role,
            cursor=cursor,
            override_model=body.model_id,
            model_from_runtime=runtime_model,
            attachment_ids=body.attachment_ids,
            permission_mode=permission_mode,
            execution_profile=body.execution_profile,
            action_reply=body.action_reply,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
