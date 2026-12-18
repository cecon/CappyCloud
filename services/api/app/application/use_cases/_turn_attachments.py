"""Anexos que entram no turno: os da mensagem atual e os de mensagens anteriores."""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence

from app.application.use_cases import _attachments_helpers as _att
from app.domain.entities import MessageAttachment
from app.ports.repositories import AiModelCapabilityLookup, AttachmentRepository
from app.ports.services import AttachmentStorage

# Pergunta que fala dos arquivos ou contesta algo dito sobre eles: os anexos
# anteriores voltam com o conteúdo para o agente reconferir.
_ASKS_ABOUT_FILES = re.compile(
    r"\b(anex\w*|arquiv\w*|xml|json|csv|pdf|txt|log|planilha\w*|documento\w*|"
    r"viu|confer\w*|reconfer\w*|certeza|errad\w*|linha\w*|campo\w*|tag\w*)\b",
    re.IGNORECASE,
)
_MIN_STEM_CHARS = 4


def asks_about_files(question: str, files: Sequence[MessageAttachment]) -> bool:
    """A pergunta cita os arquivos (pelo nome ou por palavras como anexo/xml/viu)."""
    if _ASKS_ABOUT_FILES.search(question):
        return True
    text = question.lower()
    for att in files:
        stem = att.original_filename.rsplit(".", 1)[0].lower()
        if len(stem) >= _MIN_STEM_CHARS and stem in text:
            return True
    return False


async def _previous_files(
    attachments: AttachmentRepository, conversation_id: uuid.UUID, current_ids: set[uuid.UUID]
) -> list[MessageAttachment]:
    try:
        atts = await attachments.list_for_conversation(conversation_id)
    except Exception:
        return []
    return [
        att
        for att in atts
        if att.id not in current_ids
        and att.kind != "image"
        and not att.mime_type.startswith("image/")
    ]


async def _with_previous_attachments(
    attachments: AttachmentRepository | None,
    storage: AttachmentStorage | None,
    conversation_id: uuid.UUID,
    attachment_ids: list[uuid.UUID] | None,
    content: str,
    prompt: str,
) -> str:
    """Anexos de mensagens anteriores: conteúdo só quando a pergunta fala deles.

    Voltar com o conteúdo em todo turno encarecia a conversa inteira; nas outras
    perguntas o agente recebe só os nomes, para saber que os arquivos existem.
    """
    if attachments is None:
        return prompt
    previous = await _previous_files(attachments, conversation_id, set(attachment_ids or []))
    if not previous:
        return prompt
    if asks_about_files(content, previous):
        return await _att.inject_previous_attachments(
            attachments, conversation_id, attachment_ids, content, prompt, storage=storage
        )
    names = ", ".join(f"`{att.original_filename}`" for att in previous)
    return (
        "## Arquivos anexados em mensagens anteriores desta conversa\n\n"
        f"{names}. O conteúdo não veio neste turno porque a pergunta não fala "
        "deles. Se a resposta depender desses arquivos, diga isso e peça para o "
        "usuário citar o arquivo na pergunta.\n\n---\n\n" + prompt
    )


async def _session_files(
    attachments: AttachmentRepository | None,
    storage: AttachmentStorage | None,
    conversation_id: uuid.UUID,
    attachment_ids: list[uuid.UUID],
) -> list[dict]:
    """Anexos que não são imagem, inteiros, para o pipeline gravar na sessão.

    O prompt leva só parte dos arquivos grandes; com o arquivo na pasta da
    sessão o agente procura nele o que faltou (``save_to_session``).
    """
    if attachments is None or storage is None:
        return []
    try:
        atts = await attachments.list_by_ids(attachment_ids, conversation_id)
    except Exception:
        return []
    files: list[dict] = []
    for att in atts:
        if att.kind == "image" or att.mime_type.lower().startswith("image/"):
            continue
        try:
            data = await storage.read(att.storage_path)
        except Exception:
            continue
        files.append(
            {
                "mime_type": att.mime_type,
                "data": data,
                "original_filename": att.original_filename,
                "save_to_session": True,
            }
        )
    return files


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
    """Devolve (prompt com os anexos, payload para o pipeline ou ``None``).

    O payload leva as imagens nativas para o modelo e os outros anexos inteiros
    (``save_to_session``), que o pipeline grava na pasta da sessão.
    """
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
        files = await _session_files(attachments, storage, conversation_id, attachment_ids)
        payload = [*(payload or []), *files] or None
    # O Claude CLI retoma a sessão e já tem os anexos anteriores no histórico.
    if not model_from_runtime:
        prompt = await _with_previous_attachments(
            attachments, storage, conversation_id, attachment_ids, content, prompt
        )
    return prompt, payload
