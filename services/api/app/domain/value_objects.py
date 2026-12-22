"""Value objects — pure validation functions. No external dependencies.

Pydantic validators in schemas.py delegate to these functions (DRY).
"""

from __future__ import annotations

import re
import uuid
from enum import StrEnum

# Alinhado ao frontend (validation.ts) — evita rejeições estritas do EmailStr.
_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")

_PASSWORD_MIN_LEN = 8


class PermissionMode(StrEnum):
    REQUEST_PERMISSIONS = "request_permissions"
    ACCEPT_EDITS = "accept_edits"
    PLAN = "plan"
    AUTO = "auto"
    BYPASS_PERMISSIONS = "bypass_permissions"


DEFAULT_PERMISSION_MODE = PermissionMode.BYPASS_PERMISSIONS.value


class SandboxRuntime(StrEnum):
    """Orquestrador do container da sandbox."""

    COMPOSE = "compose"
    SWARM = "swarm"


class AgentRuntime(StrEnum):
    """Runtime do agente dentro da sandbox (``Sandbox.runtime`` é o orquestrador)."""

    OPENCLAUDE = "openclaude"
    CLAUDE_CLI = "claude_cli"


class ExecutionProfile(StrEnum):
    FAST = "fast"
    MEDIUM = "medium"
    DEEP = "deep"


DEFAULT_EXECUTION_PROFILE = ExecutionProfile.MEDIUM.value


class UserWorkspaceStatus(StrEnum):
    PREPARING = "preparing"
    READY = "ready"
    REPAIRING = "repairing"
    DIRTY = "dirty"
    MISSING = "missing"
    UNAUTHORIZED = "unauthorized"
    ERROR = "error"


DEFAULT_USER_WORKSPACE_STATUS = UserWorkspaceStatus.PREPARING.value


def validate_email(raw: str) -> str:
    """Normaliza e valida o formato do email.

    Returns:
        Email em minúsculas sem espaços.

    Raises:
        ValueError: se o formato for inválido.
    """
    value = str(raw).strip().lower()
    if not value:
        raise ValueError("Email é obrigatório.")
    if not _EMAIL_RE.fullmatch(value):
        raise ValueError("Email inválido. Use o formato nome@dominio.com.")
    return value


def validate_password(raw: str) -> str:
    """Valida comprimento mínimo da password.

    Returns:
        Password sem modificações.

    Raises:
        ValueError: se tiver menos de 8 caracteres.
    """
    if len(raw) < _PASSWORD_MIN_LEN:
        raise ValueError(f"A password deve ter pelo menos {_PASSWORD_MIN_LEN} caracteres.")
    return raw


def validate_permission_mode(raw: object | None) -> str:
    """Normaliza e valida o modo de permissão da sessão."""
    if raw is None:
        return DEFAULT_PERMISSION_MODE
    value = str(raw).strip()
    try:
        return PermissionMode(value).value
    except ValueError as exc:
        allowed = ", ".join(mode.value for mode in PermissionMode)
        raise ValueError(f"modo de permissão inválido. Use um de: {allowed}.") from exc


TICKET_NUMBER_MAX_LEN = 64


def normalize_ticket_number(raw: object | None) -> str | None:
    """Número do chamado sem espaços nem ``#`` na frente; vazio vira ``None``."""
    if raw is None:
        return None
    value = str(raw).strip().lstrip("#").strip()
    if len(value) > TICKET_NUMBER_MAX_LEN:
        raise ValueError(f"Número do chamado com mais de {TICKET_NUMBER_MAX_LEN} caracteres.")
    return value or None


def validate_execution_profile(raw: object | None) -> str:
    """Normaliza e valida o perfil de execucao da mensagem."""
    if raw is None:
        return DEFAULT_EXECUTION_PROFILE
    value = str(raw).strip()
    try:
        return ExecutionProfile(value).value
    except ValueError as exc:
        allowed = ", ".join(profile.value for profile in ExecutionProfile)
        raise ValueError(f"perfil de execucao invalido. Use um de: {allowed}.") from exc


def validate_user_workspace_status(raw: object | None) -> str:
    """Normaliza e valida o estado de workspace persistente do utilizador."""
    if raw is None:
        return DEFAULT_USER_WORKSPACE_STATUS
    value = str(raw).strip()
    try:
        return UserWorkspaceStatus(value).value
    except ValueError as exc:
        allowed = ", ".join(status.value for status in UserWorkspaceStatus)
        raise ValueError(f"estado de workspace inválido. Use um de: {allowed}.") from exc


# Modelos do Claude CLI (assinatura do `claude login` da sandbox, fora do catálogo).
CLAUDE_CLI_MODEL_IDS = frozenset({"claude-cli/opus", "claude-cli/sonnet", "claude-cli/haiku"})


def is_claude_cli_model(model_id: str | None) -> bool:
    return (model_id or "") in CLAUDE_CLI_MODEL_IDS


# Zendesk pelo gateway WSO2 (APIM): host, base path, consumer key e tag.
ZENDESK_HOST_MAX_LEN = 512
ZENDESK_BASE_PATH_MAX_LEN = 256
ZENDESK_CONSUMER_KEY_MAX_LEN = 256
ZENDESK_TAG_MAX_LEN = 80
DEFAULT_ZENDESK_BASE_PATH = "zendesk-totvs-gestao/v1.0"
_ZENDESK_HOST_RE = re.compile(r"^https://([A-Za-z0-9.-]+)(:\d{1,5})?(/[A-Za-z0-9._~/-]*)?$")
# O secret do APIM só pode ir para os gateways da TOTVS (produção e homologação):
# admin de workspace edita o host, e um host livre mandaria a credencial para fora.
ZENDESK_ALLOWED_HOSTS = frozenset({"apimprod.totvs.com.br", "apimqa.totvs.com.br"})
_ZENDESK_BASE_PATH_RE = re.compile(r"^[A-Za-z0-9._~-]+(/[A-Za-z0-9._~-]+)*$")
_ZENDESK_TAG_RE = re.compile(r"^[a-z0-9_/-]+$")
_ZENDESK_CONSUMER_KEY_RE = re.compile(r"^\S+$")


def _blank_to_none(raw: object | None) -> str | None:
    value = "" if raw is None else str(raw).strip()
    return value or None


def normalize_zendesk_apim_host(raw: object | None) -> str | None:
    """Host ``https://`` do APIM (com o prefixo da API), sem ``/`` no fim."""
    value = _blank_to_none(raw)
    if value is None:
        return None
    match = _ZENDESK_HOST_RE.match(value)
    if len(value) > ZENDESK_HOST_MAX_LEN or not match:
        raise ValueError("Host do APIM inválido: use https://host/caminho, sem espaços.")
    if match.group(1).lower() not in ZENDESK_ALLOWED_HOSTS:
        allowed = ", ".join(sorted(ZENDESK_ALLOWED_HOSTS))
        raise ValueError(f"Host do APIM não permitido: use um destes: {allowed}.")
    return value.rstrip("/")


def normalize_zendesk_base_path(raw: object | None) -> str | None:
    """Base path da API no gateway, sem ``/`` nas pontas; vazio = padrão."""
    value = _blank_to_none(raw)
    if value is None:
        return None
    value = value.strip("/")
    if len(value) > ZENDESK_BASE_PATH_MAX_LEN or not _ZENDESK_BASE_PATH_RE.match(value):
        raise ValueError("Base path inválido: use algo como zendesk-totvs-gestao/v1.0.")
    return value


def normalize_zendesk_consumer_key(raw: object | None) -> str | None:
    value = _blank_to_none(raw)
    if value is None:
        return None
    if len(value) > ZENDESK_CONSUMER_KEY_MAX_LEN or not _ZENDESK_CONSUMER_KEY_RE.match(value):
        raise ValueError("Consumer key inválida: sem espaços, até 256 caracteres.")
    return value


def normalize_zendesk_tag(raw: object | None) -> str | None:
    """Tag do Zendesk: minúsculas, dígitos, ``_``, ``-`` e ``/``; sem espaços."""
    value = _blank_to_none(raw)
    if value is None:
        return None
    value = value.lower()
    if len(value) > ZENDESK_TAG_MAX_LEN or not _ZENDESK_TAG_RE.match(value):
        raise ValueError("Tag inválida: use letras minúsculas, números, _, - ou /, sem espaços.")
    return value


def zendesk_ticket_id(ticket_number: str | None) -> int | None:
    """Id do chamado no Zendesk (inteiro positivo) ou ``None`` se não for numérico."""
    value = (ticket_number or "").strip()
    if not value.isascii() or not value.isdigit():
        return None
    number = int(value)
    return number if number > 0 else None


def provider_allows_workspace(
    workspace_ids: list | None, workspace_id: uuid.UUID | str | None
) -> bool:
    """Provider de IA pode atender uma conversa deste workspace?

    Lista vazia libera o provider para tudo (inclusive conversa sem workspace).
    Com lista, só os workspaces dela; conversa sem workspace fica de fora.
    """
    if not workspace_ids:
        return True
    if workspace_id is None:
        return False
    return str(workspace_id) in {str(w) for w in workspace_ids}


_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def validate_import_path(value: str) -> str:
    """Pasta de uma regra de importação de artefatos: relativa, sem ``..`` nem ``.git``.

    Normaliza ``a\b/`` para ``a/b``. Levanta ``ValueError`` com a razão.
    """
    raw = str(value or "").strip().replace("\\", "/")
    if not raw:
        raise ValueError("a pasta não pode ser vazia")
    if raw.startswith("/") or _DRIVE_RE.match(raw):
        raise ValueError(f"use caminho relativo: {value}")
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts) or "\0" in raw:
        raise ValueError(f"caminho inválido: {value}")
    if parts[0].lower() == ".git":
        raise ValueError("a pasta .git não pode ser destino")
    return "/".join(parts)
