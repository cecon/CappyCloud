"""Anexos que não são imagem vão inteiros para ``<sessão>/anexos/``.

Caso de produção (16/12/2026): um TXT do SPED com 14.049 linhas chegou ao agente
só com as linhas 1-62, e ele respondeu "faltam dados" sem ver o registro E110.
"""

from __future__ import annotations

import base64
import json

import httpx
import pytest

from tests.unit.agent_runtime_test_loader import ROOT, load_agent_module

session_files = load_agent_module(
    "services.cappycloud_agent._session_files",
    ROOT / "services/cappycloud_agent/_session_files.py",
)

SESSION = "/repos/workspaces/protheus-azure-sped/sessions/2c7aa4ee6fb5"
IMAGE = {"mime_type": "image/png", "data": b"png", "original_filename": "print.png"}
TXT = {
    "mime_type": "text/plain",
    "data": b"|E110|0|",
    "original_filename": "sped_nov_2026.txt",
    "save_to_session": True,
}


def test_separa_imagens_do_modelo_dos_arquivos_da_sessao() -> None:
    assert session_files.split_session_files([IMAGE, TXT]) == ([IMAGE], [TXT])
    assert session_files.split_session_files([TXT]) == (None, [TXT])
    assert session_files.split_session_files(None) == (None, [])


def test_nome_do_arquivo_sem_pasta_nem_caracteres_estranhos() -> None:
    assert session_files.safe_filename("C:\\docs\\SPED - erro apuração Nov.txt") == (
        "SPED - erro apuração Nov.txt"
    )
    assert session_files.safe_filename("../../.env") == "env"
    assert session_files.safe_filename("a;b|c.txt") == "a_b_c.txt"
    assert session_files.safe_filename("...") == "anexo"


def _client(monkeypatch: pytest.MonkeyPatch, handler) -> None:  # type: ignore[no-untyped-def]
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        session_files.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler)),
    )


async def test_grava_na_sessao_e_lista_no_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        sent.append(body)
        assert request.url.path == "/worktree/write-attachment"
        return httpx.Response(200, json={"path": f"{SESSION}/anexos/{body['filename']}"})

    _client(monkeypatch, handler)

    paths = await session_files.save_session_files("http://sandbox:8080/", SESSION, [TXT])

    assert paths == [f"{SESSION}/anexos/sped_nov_2026.txt"]
    assert sent[0]["worktree_path"] == SESSION
    assert base64.b64decode(sent[0]["content_base64"]) == b"|E110|0|"
    section = session_files.session_files_section(paths)
    assert f"`{SESSION}/anexos/sped_nov_2026.txt`" in section
    assert "Grep" in section


async def test_falha_ao_gravar_nao_derruba_o_turno(monkeypatch: pytest.MonkeyPatch) -> None:
    _client(monkeypatch, lambda request: httpx.Response(400, json={"error": "x"}))

    assert await session_files.save_session_files("http://sandbox", SESSION, [TXT]) == []
    assert session_files.session_files_section([]) == ""
    assert await session_files.save_session_files("", SESSION, [TXT]) == []
