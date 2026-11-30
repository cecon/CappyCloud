"""Cliente do Zendesk pelo gateway WSO2: token, leitura das tags, PUT e 429."""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx
import pytest
from app.adapters.secondary import zendesk_client
from app.adapters.secondary.zendesk_client import (
    ApimClientCredentialsAuth,
    ZendeskAuthError,
    ZendeskTicketTagger,
    ticket_url,
)
from app.ports.ticket_tags import TicketTagger, ZendeskConfig

from tests.conftest import FakeTicketTagger

HOST = "https://apimqa.totvs.com.br/api-homologacao"
CONFIG = ZendeskConfig(
    apim_host=HOST,
    base_path="zendesk-totvs-gestao/v1.0",
    consumer_key="ck-123",
    consumer_secret="s3cr3t-valor",
    tag="projeto_agente_ia_nfse",
)
TICKET = f"{HOST}/zendesk-totvs-gestao/v1.0/tickets/4321"


class Gateway:
    """APIM + Zendesk falsos: guarda as tags do chamado e registra as chamadas."""

    def __init__(self, tags: list[str] | None = None) -> None:
        self.tags = list(tags or [])
        self.requests: list[httpx.Request] = []
        self.token_body: dict[str, Any] = {"access_token": "tok-1", "expires_in": 3600}
        self.queue: list[httpx.Response] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.queue:
            return self.queue.pop(0)
        if request.url == f"{HOST}/token":
            return httpx.Response(200, json=self.token_body)
        if request.method == "GET" and request.url == f"{TICKET}/tags":
            return httpx.Response(200, json={"tags": self.tags})
        if request.method == "PUT" and request.url == TICKET:
            self.tags = json.loads(request.content)["ticket"]["tags"]
            return httpx.Response(200, json={"ticket": {"tags": self.tags}})
        return httpx.Response(404)

    def calls(self) -> list[tuple[str, str]]:
        return [(r.method, str(r.url)) for r in self.requests]


@pytest.fixture
def gateway(monkeypatch: pytest.MonkeyPatch) -> Gateway:
    gw = Gateway()
    transport = httpx.MockTransport(gw.handler)

    class _Client(httpx.AsyncClient):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(transport=transport, **kwargs)

    monkeypatch.setattr(zendesk_client.httpx, "AsyncClient", _Client)
    return gw


def _tagger(**kwargs: Any) -> tuple[ZendeskTicketTagger, list[float]]:
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    return ZendeskTicketTagger(sleep=sleep, **kwargs), slept


def test_ticket_url_monta_o_caminho_do_gateway() -> None:
    assert ticket_url(CONFIG, 4321) == TICKET


async def test_pede_token_le_as_tags_e_grava_somando_a_nossa(gateway: Gateway) -> None:
    gateway.tags = ["nfse", "urgente"]
    tagger, _ = _tagger()

    assert await tagger.add_tag(CONFIG, 4321, "projeto_agente_ia_nfse") is True

    assert gateway.calls() == [
        ("POST", f"{HOST}/token"),
        ("GET", f"{TICKET}/tags"),
        ("PUT", TICKET),
    ]
    token, get, put = gateway.requests
    basic = base64.b64encode(b"ck-123:s3cr3t-valor").decode()
    assert token.headers["Authorization"] == f"Basic {basic}"
    assert token.headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert token.content == b"grant_type=client_credentials"
    assert get.headers["Authorization"] == "Bearer tok-1"
    assert put.headers["Authorization"] == "Bearer tok-1"
    # O PUT substitui a lista: só "ticket.tags", com as que já existiam.
    assert json.loads(put.content) == {
        "ticket": {"tags": ["nfse", "urgente", "projeto_agente_ia_nfse"]}
    }
    assert gateway.tags == ["nfse", "urgente", "projeto_agente_ia_nfse"]


async def test_tag_que_ja_existe_nao_faz_put(gateway: Gateway) -> None:
    gateway.tags = ["projeto_agente_ia_nfse", "nfse"]
    tagger, _ = _tagger()

    assert await tagger.add_tag(CONFIG, 4321, "projeto_agente_ia_nfse") is False
    assert [m for m, _ in gateway.calls()] == ["POST", "GET"]


async def test_tags_repetidas_no_chamado_nao_se_duplicam(gateway: Gateway) -> None:
    gateway.tags = ["nfse", "nfse"]
    tagger, _ = _tagger()
    await tagger.add_tag(CONFIG, 4321, "nova")
    assert gateway.tags == ["nfse", "nova"]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        httpx.Response(404),
        httpx.Response(200, json={"sem": "tags"}),
        httpx.Response(200, json={"tags": "nfse"}),
        httpx.Response(200, text="não é json"),
    ],
)
async def test_falha_ao_ler_as_tags_nao_faz_put(gateway: Gateway, response: httpx.Response) -> None:
    tagger, _ = _tagger()
    gateway.queue = [httpx.Response(200, json={"access_token": "tok-1"}), response]

    with pytest.raises((httpx.HTTPStatusError, ValueError)):
        await tagger.add_tag(CONFIG, 4321, "nova")
    assert "PUT" not in [m for m, _ in gateway.calls()]


async def test_429_espera_retry_after_e_tenta_de_novo(gateway: Gateway) -> None:
    tagger, slept = _tagger()
    gateway.queue = [
        httpx.Response(200, json={"access_token": "tok-1"}),
        httpx.Response(429, headers={"Retry-After": "7"}),
    ]

    assert await tagger.add_tag(CONFIG, 4321, "nova") is True
    assert slept == [7.0]
    assert [m for m, _ in gateway.calls()] == ["POST", "GET", "GET", "PUT"]


async def test_429_sem_retry_after_usa_espera_padrao_e_desiste(gateway: Gateway) -> None:
    tagger, slept = _tagger()
    gateway.queue = [
        httpx.Response(200, json={"access_token": "tok-1"}),
        *[httpx.Response(429) for _ in range(zendesk_client.MAX_ATTEMPTS)],
    ]

    with pytest.raises(httpx.HTTPStatusError):
        await tagger.add_tag(CONFIG, 4321, "nova")
    assert slept == [2.0, 5.0]
    assert [m for m, _ in gateway.calls()].count("GET") == zendesk_client.MAX_ATTEMPTS


async def test_retry_after_alto_fica_limitado(gateway: Gateway) -> None:
    tagger, slept = _tagger()
    gateway.queue = [
        httpx.Response(200, json={"access_token": "tok-1"}),
        httpx.Response(429, headers={"Retry-After": "999"}),
    ]
    await tagger.add_tag(CONFIG, 4321, "nova")
    assert slept == [30.0]


async def test_token_fica_em_cache_entre_chamadas(gateway: Gateway) -> None:
    tagger, _ = _tagger()
    await tagger.add_tag(CONFIG, 4321, "a")
    await tagger.add_tag(CONFIG, 4321, "b")
    assert [m for m, _ in gateway.calls()].count("POST") == 1


async def test_token_vencido_pede_outro(gateway: Gateway) -> None:
    now = [0.0]
    tagger, _ = _tagger(auth=ApimClientCredentialsAuth(clock=lambda: now[0]))
    await tagger.add_tag(CONFIG, 4321, "a")
    now[0] = 3600.0 - 120.0  # dentro da margem: renova
    await tagger.add_tag(CONFIG, 4321, "b")
    assert [m for m, _ in gateway.calls()].count("POST") == 2


async def test_401_renova_o_token_uma_vez(gateway: Gateway) -> None:
    tagger, _ = _tagger()
    gateway.queue = [httpx.Response(200, json={"access_token": "velho"}), httpx.Response(401)]
    gateway.token_body = {"accessToken": "novo"}

    assert await tagger.add_tag(CONFIG, 4321, "nova") is True
    assert [m for m, _ in gateway.calls()] == ["POST", "GET", "POST", "GET", "PUT"]
    assert gateway.requests[-1].headers["Authorization"] == "Bearer novo"


@pytest.mark.parametrize(
    "response",
    [httpx.Response(401), httpx.Response(200, json={}), httpx.Response(200, json=["x"])],
)
async def test_token_recusado_nao_chama_o_chamado(
    gateway: Gateway, response: httpx.Response
) -> None:
    tagger, _ = _tagger()
    gateway.queue = [response]
    with pytest.raises(ZendeskAuthError) as exc:
        await tagger.add_tag(CONFIG, 4321, "nova")
    assert "s3cr3t" not in str(exc.value)
    assert gateway.calls() == [("POST", f"{HOST}/token")]


def test_timeout_padrao_e_dez_segundos() -> None:
    assert zendesk_client.DEFAULT_TIMEOUT_SECONDS == 10.0
    assert "s3cr3t" not in repr(CONFIG)


@pytest.mark.parametrize("make", ["real", "fake"])
async def test_contrato_add_tag(gateway: Gateway, make: str) -> None:
    """Real e fake: tag nova grava (True); repetida não grava (False)."""
    tagger: TicketTagger = _tagger()[0] if make == "real" else FakeTicketTagger()
    assert await tagger.add_tag(CONFIG, 4321, "nova") is True
    assert await tagger.add_tag(CONFIG, 4321, "nova") is False
