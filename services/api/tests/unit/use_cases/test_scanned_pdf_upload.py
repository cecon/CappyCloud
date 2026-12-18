"""PDF escaneado (só imagem) vira anexo de imagem em vez de ser recusado."""

from __future__ import annotations

import io
import uuid

import pytest
from app.application.use_cases.artifact_processing import largest_pdf_image
from app.application.use_cases.attachments import UploadAttachment
from app.application.use_cases.conversations import CreateConversation
from PIL import Image

from tests.conftest import (
    InMemoryAttachmentRepository,
    InMemoryAttachmentStorage,
    InMemoryConversationRepository,
)
from tests.fakes_attachments import FakeVisionDescriber


def _image_only_pdf(*sizes: tuple[int, int]) -> bytes:
    pages = [Image.new("RGB", size, color=(200, 30, 30)) for size in sizes]
    buffer = io.BytesIO()
    pages[0].save(buffer, format="PDF", save_all=True, append_images=pages[1:])
    return buffer.getvalue()


def _blank_pdf() -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_pega_a_maior_imagem_do_pdf() -> None:
    image = largest_pdf_image(_image_only_pdf((40, 30), (120, 90)))

    assert image is not None
    assert image.mime_type in {"image/png", "image/jpeg"}
    assert Image.open(io.BytesIO(image.content)).size == (120, 90)


def test_pdf_sem_imagem_ou_invalido_nao_tem_imagem() -> None:
    assert largest_pdf_image(_blank_pdf()) is None
    assert largest_pdf_image(b"nao e pdf") is None


async def _upload(content: bytes, image_max_bytes: int = 8 * 1024 * 1024):  # type: ignore[no-untyped-def]
    user_id = uuid.uuid4()
    conv_repo = InMemoryConversationRepository()
    storage = InMemoryAttachmentStorage()
    conv = await CreateConversation(conv_repo).execute(user_id, "SPED")
    attachment = await UploadAttachment(
        conversations=conv_repo,
        attachments=InMemoryAttachmentRepository(),
        storage=storage,
        vision=FakeVisionDescriber(),
    ).execute(
        conversation_id=conv.id,
        user_id=user_id,
        original_filename="SPED - erro apuração Nov.pdf",
        mime_type="application/pdf",
        content=content,
        max_bytes=50 * 1024 * 1024,
        image_max_bytes=image_max_bytes,
    )
    return attachment, storage


async def test_pdf_escaneado_vira_imagem_descrita() -> None:
    attachment, storage = await _upload(_image_only_pdf((300, 200)))

    assert attachment.kind == "image"
    assert attachment.mime_type in {"image/png", "image/jpeg"}
    assert attachment.original_filename == "SPED - erro apuração Nov.pdf"
    assert attachment.storage_path.endswith((".png", ".jpg"))
    assert attachment.processing_status == "described"
    assert attachment.vision_description
    stored = await storage.read(attachment.storage_path)
    assert Image.open(io.BytesIO(stored)).size == (300, 200)


async def test_pdf_sem_texto_e_sem_imagem_continua_recusado() -> None:
    with pytest.raises(ValueError, match="extrair texto"):
        await _upload(_blank_pdf())


async def test_imagem_do_pdf_acima_do_limite_de_imagem_e_recusada() -> None:
    with pytest.raises(ValueError, match="extrair texto"):
        await _upload(_image_only_pdf((300, 200)), image_max_bytes=10)
