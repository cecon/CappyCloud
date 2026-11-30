"""Tag no chamado: quando dispara, validação dos campos e falha silenciosa."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import httpx
import pytest
from app.adapters.primary.http.conversation_zendesk_tag import schedule_ticket_tag
from app.application.use_cases.zendesk_ticket_tag import (
    TagTicketOnConversationStart,
    zendesk_config,
)
from app.domain.value_objects import (
    DEFAULT_ZENDESK_BASE_PATH,
    normalize_zendesk_apim_host,
    normalize_zendesk_base_path,
    normalize_zendesk_consumer_key,
    normalize_zendesk_tag,
    zendesk_ticket_id,
)
from app.infrastructure.encryption import get_encryptor
from app.ports.ticket_tags import ZendeskConfig
from fastapi import BackgroundTasks

from tests.conftest import FakeTicketTagger

FULL = {
    "apim_host": "https://apimprod.totvs.com.br/api",
    "base_path": None,
    "consumer_key": "ck",
    "consumer_secret": "segredo",
    "tag": "projeto_agente_ia_nfse",
}
CONFIG = ZendeskConfig(**{**FULL, "base_path": DEFAULT_ZENDESK_BASE_PATH})  # type: ignore[arg-type]


def test_config_completa_usa_base_path_padrao() -> None:
    config = zendesk_config(**FULL)
    assert config == CONFIG
    assert config is not None and config.base_path == "zendesk-totvs-gestao/v1.0"


def test_config_mantem_base_path_proprio() -> None:
    config = zendesk_config(**{**FULL, "base_path": "outro/v2"})
    assert config is not None and config.base_path == "outro/v2"


@pytest.mark.parametrize("missing", ["apim_host", "consumer_key", "consumer_secret", "tag"])
@pytest.mark.parametrize("empty", [None, ""])
def test_config_incompleta_desliga(missing: str, empty: str | None) -> None:
    assert zendesk_config(**{**FULL, missing: empty}) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("4321", 4321), (" 12 ", 12), ("1", 1), ("0", None), ("", None), (None, None),
     ("ABC-12", None), ("12a", None), ("-5", None), ("١٢", None), ("1.5", None)],
)  # fmt: skip
def test_id_do_chamado_so_numerico(raw: str | None, expected: int | None) -> None:
    assert zendesk_ticket_id(raw) == expected


async def test_chamado_numerico_recebe_a_tag() -> None:
    fake = FakeTicketTagger()
    assert await TagTicketOnConversationStart(fake).execute(CONFIG, "4321") is True
    assert fake.calls == [(4321, "projeto_agente_ia_nfse")]


async def test_chamado_que_ja_tem_a_tag_devolve_false() -> None:
    fake = FakeTicketTagger()
    fake.tags[4321] = ["projeto_agente_ia_nfse"]
    assert await TagTicketOnConversationStart(fake).execute(CONFIG, "4321") is False


async def test_chamado_nao_numerico_nao_chama_o_zendesk(caplog: pytest.LogCaptureFixture) -> None:
    fake = FakeTicketTagger()
    with caplog.at_level(logging.INFO):
        assert await TagTicketOnConversationStart(fake).execute(CONFIG, "INC-77") is False
    assert fake.calls == []
    assert "não é numérico" in caplog.text


@pytest.mark.parametrize("error", [httpx.ConnectTimeout("lento"), RuntimeError("x"), ValueError()])
async def test_falha_do_zendesk_nao_propaga_nem_vaza_secret(
    error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    fake = FakeTicketTagger(error=error)
    with caplog.at_level(logging.INFO):
        assert await TagTicketOnConversationStart(fake).execute(CONFIG, "4321") is False
    assert "falha ao adicionar" in caplog.text
    assert "segredo" not in caplog.text


def _ws(**overrides: object) -> SimpleNamespace:
    values = {
        "slug": "proteus",
        "zendesk_apim_host": FULL["apim_host"],
        "zendesk_base_path": None,
        "zendesk_consumer_key": "ck",
        "zendesk_consumer_secret_encrypted": get_encryptor().encrypt("segredo"),
        "zendesk_tag": "projeto_agente_ia_nfse",
    }
    return SimpleNamespace(**{**values, **overrides})


def test_agenda_a_tag_com_config_completa_e_chamado() -> None:
    background = BackgroundTasks()
    assert schedule_ticket_tag(background, FakeTicketTagger(), _ws(), "4321") is True  # type: ignore[arg-type]
    assert len(background.tasks) == 1
    assert background.tasks[0].args == (CONFIG, "4321")


@pytest.mark.parametrize(
    ("ws", "ticket"),
    [
        (_ws(), None),
        (_ws(), ""),
        (_ws(zendesk_tag=None), "4321"),
        (_ws(zendesk_consumer_secret_encrypted=None), "4321"),
        (_ws(zendesk_consumer_secret_encrypted="corrompido"), "4321"),
    ],
)
def test_nao_agenda_sem_chamado_ou_config(ws: SimpleNamespace, ticket: str | None) -> None:
    background = BackgroundTasks()
    assert schedule_ticket_tag(background, FakeTicketTagger(), ws, ticket) is False  # type: ignore[arg-type]
    assert background.tasks == []


def test_nao_agenda_sem_background_ou_tagger() -> None:
    assert schedule_ticket_tag(None, FakeTicketTagger(), _ws(), "1") is False  # type: ignore[arg-type]
    assert schedule_ticket_tag(BackgroundTasks(), None, _ws(), "1") is False  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://apimprod.totvs.com.br/api/", "https://apimprod.totvs.com.br/api"),
        (" https://apimqa.totvs.com.br/api-homologacao ", "https://apimqa.totvs.com.br/api-homologacao"),
        ("https://APIMPROD.totvs.com.br:8243", "https://APIMPROD.totvs.com.br:8243"),
        ("", None),
        (None, None),
    ],
)  # fmt: skip
def test_host_valido(raw: str | None, expected: str | None) -> None:
    assert normalize_zendesk_apim_host(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["http://apim.totvs.com.br/api", "apim.totvs.com.br", "https://a b", "https://x/?q=1",
     "https://evil.example.com/api", "https://apimprod.totvs.com.br.evil.com/api",
     "https://" + "a" * 520],
)  # fmt: skip
def test_host_invalido(raw: str) -> None:
    with pytest.raises(ValueError):
        normalize_zendesk_apim_host(raw)


def test_base_path_tira_barras_e_recusa_lixo() -> None:
    assert normalize_zendesk_base_path("/zendesk-totvs-gestao/v1.0/") == "zendesk-totvs-gestao/v1.0"
    assert normalize_zendesk_base_path("  ") is None
    for bad in ("a b", "../x?y", "a//b"):
        with pytest.raises(ValueError):
            normalize_zendesk_base_path(bad)


def test_consumer_key_sem_espacos() -> None:
    assert normalize_zendesk_consumer_key(" ck_1 ") == "ck_1"
    assert normalize_zendesk_consumer_key("") is None
    with pytest.raises(ValueError):
        normalize_zendesk_consumer_key("c k")
    with pytest.raises(ValueError):
        normalize_zendesk_consumer_key("k" * 257)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("projeto_agente_ia_nfse", "projeto_agente_ia_nfse"), ("IA-Nfse", "ia-nfse"),
     ("a/b", "a/b"), ("x" * 80, "x" * 80), (" ", None)],
)  # fmt: skip
def test_tag_valida(raw: str, expected: str | None) -> None:
    assert normalize_zendesk_tag(raw) == expected


@pytest.mark.parametrize("raw", ["com espaco", "acentuação", "a,b", "x" * 81, "tag#1"])
def test_tag_invalida(raw: str) -> None:
    with pytest.raises(ValueError):
        normalize_zendesk_tag(raw)
