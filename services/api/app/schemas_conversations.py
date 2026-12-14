"""Pydantic schemas for conversation HTTP contracts."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.domain.value_objects import (
    DEFAULT_PERMISSION_MODE,
    validate_execution_profile,
    validate_permission_mode,
)


class RepoSelection(BaseModel):
    """Um repositório selecionado para participar da sessão."""

    slug: str = Field(min_length=1, max_length=128)
    alias: str | None = Field(default=None, max_length=128)
    base_branch: str | None = Field(default=None, max_length=255)


class ConversationCreate(BaseModel):
    """Criação de conversa — modelo multi-repo."""

    title: str | None = Field(default="Nova conversa", max_length=512)
    sandbox_id: uuid.UUID | None = None
    model_id: str | None = Field(default=None, max_length=256)
    repos: list[RepoSelection] = Field(default_factory=list)
    # Workspace: ignora `repos`/`sandbox_id` e abre todos os repositórios dele.
    workspace_id: uuid.UUID | None = None
    # Número do chamado; obrigatório quando o workspace exige.
    ticket_number: str | None = Field(default=None, max_length=64)


class ConversationOut(BaseModel):
    """Metadados da conversa."""

    id: uuid.UUID
    user_id: uuid.UUID | None = None
    user_email: str | None = None
    title: str
    created_at: datetime
    updated_at: datetime
    sandbox_id: uuid.UUID | None = None
    ai_model_id: uuid.UUID | None = None
    repos: list[dict] = Field(default_factory=list)
    session_root: str | None = None
    workspace_id: uuid.UUID | None = None
    permission_mode: str = DEFAULT_PERMISSION_MODE
    worktree_exists: bool = False
    lines_added: int = 0
    lines_removed: int = 0
    files_changed: int = 0
    pr_url: str | None = None
    pr_status: str = "none"
    pr_approved: bool = False
    ci_status: str = "unknown"
    ci_url: str | None = None
    archived_at: datetime | None = None
    ticket_number: str | None = None

    model_config = {"from_attributes": True}


class ConversationPatch(BaseModel):
    """Renomear e/ou arquivar (``archived=false`` desarquiva)."""

    title: str | None = Field(default=None, max_length=512)
    archived: bool | None = None
    # Corrige o número do chamado (vazio remove).
    ticket_number: str | None = Field(default=None, max_length=80)


class PayloadSizeCategoryOut(BaseModel):
    key: str
    label: str
    size_bytes: int
    percentage: float = 0.0


class PayloadSizeBreakdownOut(BaseModel):
    total_size_bytes: int
    categories: list[PayloadSizeCategoryOut] = Field(default_factory=list)
    source: str = ""
    generated_at: str = ""


class ContextProgressOut(BaseModel):
    label: str = "Processando contexto"
    current_value: int | None = None
    limit_value: int | None = None
    percent: float | None = None
    financial: bool = False


class SubagentActivityOut(BaseModel):
    id: str
    name: str = "Subagente"
    state: str = "tool-running"
    detail: str = ""


class SubagentGroupOut(BaseModel):
    parent_turn_id: str | None = None
    label: str = "Atividade auxiliar"
    collapsible: bool = True
    activities: list[SubagentActivityOut] = Field(default_factory=list)


class MessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    created_at: datetime
    model_used: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    payload_diagnostics: PayloadSizeBreakdownOut | None = None
    # Claude CLI: {"five_hour": {"used_pct", "resets_at"}, "seven_day": {...}}.
    plan_usage: dict[str, object] | None = None

    model_config = {"from_attributes": True}


class ConversationUsage(BaseModel):
    """Totais de uso agregados por conversa."""

    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    total_cost_usd: float = 0.0
    # Custo médio por conversa no workspace (30 dias) e a faixa desta conversa.
    average_cost_usd: float | None = None
    cost_level: Literal["low", "medium", "high", "alert"] | None = None


class SendMessageBody(BaseModel):
    content: str = Field(min_length=1, max_length=1_000_000)
    model_id: str | None = Field(default=None, max_length=256)
    attachment_ids: list[uuid.UUID] | None = None
    permission_mode: str | None = Field(default=None, max_length=32)
    execution_profile: str | None = Field(default=None, max_length=16)
    action_reply: bool = False

    @field_validator("permission_mode")
    @classmethod
    def permission_mode_valid(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return validate_permission_mode(v)

    @field_validator("execution_profile")
    @classmethod
    def execution_profile_valid(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return validate_execution_profile(v)
