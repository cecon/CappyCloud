"""Anexos de mensagens anteriores continuam disponíveis nos turnos seguintes.

Caso de produção (08/12/2026): no 2º turno o agente não tinha mais os XMLs e,
contestado, retirou uma afirmação verdadeira sobre o bloco <deducoes>.
"""

from __future__ import annotations

import uuid

import pytest
from app.application.use_cases._turn_attachments import prepare_turn_attachments
from app.application.use_cases.attachments import UploadAttachment
from app.application.use_cases.conversations import CreateConversation

from tests.conftest import (
    InMemoryAttachmentRepository,
    InMemoryAttachmentStorage,
    InMemoryConversationRepository,
)
from tests.fakes_attachments import FakeVisionDescriber

UNICO = (
    b"<rps><valtotal>42134.63</valtotal><deducoes><deducao>"
    b"<cpfcnpj>00000000000191</cpfcnpj><numeronf>1</numeronf></deducao></deducoes></rps>"
)
QUESTION = "Aonde voce viu o CNPJ 00000000000191?"


async def _conversation_with_upload(
    content: bytes = UNICO, filename: str = "unico.xml"
) -> tuple[InMemoryAttachmentRepository, InMemoryAttachmentStorage, uuid.UUID, uuid.UUID]:
    user_id = uuid.uuid4()
    conv_repo = InMemoryConversationRepository()
    repo = InMemoryAttachmentRepository()
    storage = InMemoryAttachmentStorage()
    conv = await CreateConversation(conv_repo).execute(user_id, "E0429 Cariacica")
    att = await UploadAttachment(
        conversations=conv_repo, attachments=repo, storage=storage, vision=FakeVisionDescriber()
    ).execute(
        conversation_id=conv.id,
        user_id=user_id,
        original_filename=filename,
        mime_type="application/xml",
        content=content,
        max_bytes=50 * 1024 * 1024,
        image_max_bytes=8 * 1024 * 1024,
    )
    return repo, storage, conv.id, att.id


async def _prepare(repo, storage, conv_id, ids, *, runtime: bool = False) -> str:
    prompt, _ = await prepare_turn_attachments(
        attachments=repo,
        storage=storage,
        model_caps=None,
        conversation_id=conv_id,
        attachment_ids=ids,
        content=QUESTION,
        prompt=QUESTION,
        effective_model=None,
        model_from_runtime=runtime,
    )
    return prompt


@pytest.mark.asyncio
async def test_follow_up_turn_brings_back_previous_attachment() -> None:
    repo, storage, conv_id, _ = await _conversation_with_upload()

    prompt = await _prepare(repo, storage, conv_id, None)

    assert "Arquivos anexados em mensagens anteriores" in prompt
    assert "`unico.xml`" in prompt
    assert "<cpfcnpj>00000000000191</cpfcnpj>" in prompt
    assert prompt.endswith(QUESTION)


@pytest.mark.asyncio
async def test_turn_that_sends_the_file_does_not_repeat_it() -> None:
    repo, storage, conv_id, att_id = await _conversation_with_upload()

    prompt = await _prepare(repo, storage, conv_id, [att_id])

    assert "Arquivos anexados pelo utilizador" in prompt
    assert "mensagens anteriores" not in prompt
    assert prompt.count("<cpfcnpj>00000000000191</cpfcnpj>") == 1


@pytest.mark.asyncio
async def test_claude_cli_runtime_keeps_attachments_in_its_own_history() -> None:
    repo, storage, conv_id, _ = await _conversation_with_upload()

    assert await _prepare(repo, storage, conv_id, None, runtime=True) == QUESTION


@pytest.mark.asyncio
async def test_conversation_without_attachments_is_unchanged() -> None:
    repo = InMemoryAttachmentRepository()
    prompt = await _prepare(repo, InMemoryAttachmentStorage(), uuid.uuid4(), None)
    assert prompt == QUESTION


@pytest.mark.asyncio
async def test_large_previous_attachment_goes_as_excerpts_within_budget() -> None:
    big = ("\n".join(f"<linha>{i:06d} conteudo do lote</linha>" for i in range(5000))).encode()
    repo, storage, conv_id, _ = await _conversation_with_upload(big, "lote.xml")

    prompt = await _prepare(repo, storage, conv_id, None)

    assert "Arquivos anexados em mensagens anteriores" in prompt
    assert "Vão só trechos" in prompt
    assert len(prompt) < 80_000


async def _prepare_question(repo, storage, conv_id, question: str) -> str:
    prompt, _ = await prepare_turn_attachments(
        attachments=repo,
        storage=storage,
        model_caps=None,
        conversation_id=conv_id,
        attachment_ids=None,
        content=question,
        prompt=question,
        effective_model=None,
        model_from_runtime=False,
    )
    return prompt


@pytest.mark.asyncio
async def test_question_not_about_the_files_gets_only_their_names() -> None:
    """Custo: o conteúdo não volta em toda pergunta da conversa."""
    repo, storage, conv_id, _ = await _conversation_with_upload()
    question = "E como fica a retenção de ISS para Cariacica?"

    prompt = await _prepare_question(repo, storage, conv_id, question)

    assert "`unico.xml`" in prompt
    assert "<cpfcnpj>" not in prompt
    assert "a pergunta não fala deles" in prompt
    assert prompt.endswith(question)


@pytest.mark.parametrize(
    "question",
    [
        "Aonde voce viu o CNPJ 00000000000191?",
        "Confere de novo no XML",
        "olha o anexo que mandei",
        "tem certeza? no unico não tem isso",
    ],
)
@pytest.mark.asyncio
async def test_question_about_the_files_brings_their_content(question: str) -> None:
    repo, storage, conv_id, _ = await _conversation_with_upload()

    prompt = await _prepare_question(repo, storage, conv_id, question)

    assert "<cpfcnpj>00000000000191</cpfcnpj>" in prompt


@pytest.mark.asyncio
async def test_anexo_que_nao_e_imagem_vai_inteiro_para_a_sessao() -> None:
    repo, storage, conv_id, att_id = await _conversation_with_upload()

    _, payload = await prepare_turn_attachments(
        attachments=repo,
        storage=storage,
        model_caps=None,
        conversation_id=conv_id,
        attachment_ids=[att_id],
        content=QUESTION,
        prompt=QUESTION,
        effective_model=None,
        model_from_runtime=True,
    )

    assert payload == [
        {
            "mime_type": "application/xml",
            "data": UNICO,
            "original_filename": "unico.xml",
            "save_to_session": True,
        }
    ]
