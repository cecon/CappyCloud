"""Cliente do Zendesk (NUX) pelo gateway WSO2 da empresa (APIM).

O Cappy não fala com o Zendesk direto. Fluxo:

1. ``POST {host}/token`` com ``grant_type=client_credentials`` e
   ``Authorization: Basic base64(consumer_key:consumer_secret)`` → access token
   (vale ~3600 s; fica em memória até perto de vencer).
2. ``GET {host}/{base_path}/tickets/{id}/tags`` → tags atuais. Obrigatório: o
   ``PUT`` do gateway SUBSTITUI a lista inteira (ignora ``additional_tags``).
3. ``PUT {host}/{base_path}/tickets/{id}`` com ``{"ticket": {"tags": [...]}}``
   = tags atuais + a nossa. Se a tag já está lá, não faz o ``PUT``.

429 (limite compartilhado do gateway) tem poucas novas tentativas, com espera.
A autenticação (``ZendeskAuth``) fica separada das chamadas do chamado.

Nunca registrar consumer secret nem access token em log.
"""

from __future__ import annotations

import asyncio
import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from app.ports.ticket_tags import TicketTagger, ZendeskConfig

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 10.0
_EXPIRY_MARGIN_SECONDS = 120.0
_DEFAULT_EXPIRES_IN = 3600.0
MAX_ATTEMPTS = 3
_BACKOFF_SECONDS = (2.0, 5.0)
_MAX_RETRY_AFTER_SECONDS = 30.0

Sleep = Callable[[float], Awaitable[None]]


def token_url(config: ZendeskConfig) -> str:
    return f"{config.apim_host}/token"


def ticket_url(config: ZendeskConfig, ticket_id: int) -> str:
    """URL do chamado no gateway; ``/tags`` no fim lê as tags atuais."""
    return f"{config.apim_host}/{config.base_path}/tickets/{ticket_id}"


class ZendeskAuthError(RuntimeError):
    """O APIM não devolveu um access token utilizável."""


class ZendeskAuth(ABC):
    @abstractmethod
    async def authorization(self, client: httpx.AsyncClient, config: ZendeskConfig) -> str:
        """Valor do header ``Authorization`` para chamar o gateway."""

    def invalidate(self, config: ZendeskConfig) -> None:  # noqa: B027 - opcional
        """Esquece a credencial em cache (ex.: depois de um 401)."""


class ApimClientCredentialsAuth(ZendeskAuth):
    """Token do APIM por client credentials, em memória até perto de vencer."""

    def __init__(self, clock: Callable[[], float] | None = None) -> None:
        self._clock = clock or time.monotonic
        self._cache: dict[tuple[str, str], tuple[str, float]] = {}

    async def authorization(self, client: httpx.AsyncClient, config: ZendeskConfig) -> str:
        key = (config.apim_host, config.consumer_key)
        cached = self._cache.get(key)
        now = self._clock()
        if cached and cached[1] > now:
            return f"Bearer {cached[0]}"
        response = await client.post(
            token_url(config),
            data={"grant_type": "client_credentials"},
            auth=(config.consumer_key, config.consumer_secret),
        )
        if response.status_code >= 400:
            raise ZendeskAuthError(f"APIM recusou o token (HTTP {response.status_code}).")
        token, expires_in = _parse_token(response)
        self._cache[key] = (token, now + max(expires_in - _EXPIRY_MARGIN_SECONDS, 0.0))
        return f"Bearer {token}"

    def invalidate(self, config: ZendeskConfig) -> None:
        self._cache.pop((config.apim_host, config.consumer_key), None)


def _parse_token(response: httpx.Response) -> tuple[str, float]:
    try:
        body = response.json()
        token = str(body.get("access_token") or body.get("accessToken") or "")
        expires_in = float(body.get("expires_in") or _DEFAULT_EXPIRES_IN)
    except (AttributeError, TypeError, ValueError) as exc:
        raise ZendeskAuthError("APIM respondeu sem access_token.") from exc
    if not token:
        raise ZendeskAuthError("APIM respondeu sem access_token.")
    return token, expires_in


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    raw = response.headers.get("Retry-After", "")
    try:
        return min(max(float(raw), 0.0), _MAX_RETRY_AFTER_SECONDS)
    except ValueError:
        return _BACKOFF_SECONDS[min(attempt, len(_BACKOFF_SECONDS) - 1)]


def _raise_for_status(response: httpx.Response, what: str) -> None:
    if response.status_code >= 400:
        raise httpx.HTTPStatusError(
            f"Gateway do Zendesk respondeu HTTP {response.status_code} ao {what}.",
            request=response.request,
            response=response,
        )


def _current_tags(response: httpx.Response) -> list[str]:
    try:
        tags = response.json()["tags"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Gateway do Zendesk respondeu tags num formato inesperado.") from exc
    if not isinstance(tags, list):
        raise ValueError("Gateway do Zendesk respondeu tags num formato inesperado.")
    return [str(tag) for tag in tags]


class ZendeskTicketTagger(TicketTagger):
    def __init__(
        self,
        auth: ZendeskAuth | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._auth = auth or ApimClientCredentialsAuth()
        self._timeout = timeout
        self._sleep = sleep

    async def add_tag(self, config: ZendeskConfig, ticket_id: int, tag: str) -> bool:
        url = ticket_url(config, ticket_id)
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            got = await self._send(client, config, "GET", f"{url}/tags")
            _raise_for_status(got, "ler as tags")
            current = _current_tags(got)
            if tag in current:
                return False
            # O PUT substitui a lista: manda as atuais + a nossa, sem repetir.
            merged = list(dict.fromkeys([*current, tag]))
            put = await self._send(client, config, "PUT", url, {"ticket": {"tags": merged}})
            _raise_for_status(put, "gravar as tags")
        return True

    async def _send(
        self,
        client: httpx.AsyncClient,
        config: ZendeskConfig,
        method: str,
        url: str,
        body: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """Uma chamada ao gateway: renova o token num 401, espera e repete num 429."""
        refreshed = False
        attempt = 0
        while True:
            header = await self._auth.authorization(client, config)
            response = await client.request(
                method, url, json=body, headers={"Authorization": header}
            )
            if response.status_code == 401 and not refreshed:
                refreshed = True
                self._auth.invalidate(config)
                continue
            attempt += 1
            if response.status_code != 429 or attempt >= MAX_ATTEMPTS:
                return response
            delay = _retry_delay(response, attempt - 1)
            log.info("Zendesk: limite do gateway (429); nova tentativa em %.0f s.", delay)
            await self._sleep(delay)


_default_tagger: ZendeskTicketTagger | None = None


def get_ticket_tagger() -> TicketTagger:
    """Instância única: o cache do token vale entre requisições."""
    global _default_tagger
    if _default_tagger is None:
        _default_tagger = ZendeskTicketTagger()
    return _default_tagger
