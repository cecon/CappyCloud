"""Anexos que entram no turno: os da mensagem atual e os de mensagens anteriores."""

from __future__ import annotations

import uuid

from app.application.use_cases import _attachments_helpers as _att
from app.ports.repositories import AiModelCapabilityLookup, AttachmentRepository
from app.ports.services import AttachmentStorage


async def prepare_turn_attachments(
    *,
    attachments: AttachmentRepository | None,
    storage: AttachmentStorage | None,
    model_caps: AiModelCapabilityLookup | None,
    conversation_id: uuid.UUID,
    attachment_ids: list[uuid.UUID] | None,
    content: str,
    prompt: str,
    effective_model: str | None,
    model_from_runtime: bool,
) -> tuple[str, list[dict] | None]:
    """Devolve (prompt com os anexos, imagens nativas para o modelo ou ``None``)."""
    payload: list[dict] | None = None
    if attachment_ids:
        # Claude lê imagens direto; o catálogo não conhece os modelos do Claude CLI.
        native = model_from_runtime or await _att.can_send_native_vision(
            model_caps, effective_model
        )
        if native:
            payload = await _att.load_attachment_bytes(
                attachments, storage, conversation_id, attachment_ids
            )
        else:
            prompt = await _att.inject_attachments(
                attachments, conversation_id, attachment_ids, prompt
            )
        prompt = await _att.inject_artifact_chunks(
            attachments, conversation_id, attachment_ids, content, prompt, storage=storage
        )
    # O Claude CLI retoma a sessão e já tem os anexos anteriores no histórico.
    if not model_from_runtime:
        prompt = await _att.inject_previous_attachments(
            attachments, conversation_id, attachment_ids, content, prompt, storage=storage
        )
    return prompt, payload
