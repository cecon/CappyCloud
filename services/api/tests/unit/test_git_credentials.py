"""O token do provedor git não fica na fila: é decifrado na hora de chamar o sandbox."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from app.adapters.primary.http.git_providers import _enqueue_git_auth_for_all_sandboxes
from app.adapters.primary.http.repositories_admin import _enqueue_clone
from app.infrastructure.git_credentials import with_git_credentials

PROVIDER_ID = uuid.uuid4()


class _Encryptor:
    def decrypt(self, value: str) -> str:
        return value.removeprefix("enc:")


def _session(provider: object | None) -> AsyncMock:
    session = AsyncMock()
    session.get = AsyncMock(return_value=provider)
    session.add = lambda obj: session.added.append(obj)
    session.added = []
    return session


def _provider(token: str = "enc:pat-novo") -> SimpleNamespace:
    return SimpleNamespace(
        id=PROVIDER_ID, token_encrypted=token, provider_type="azure_devops", base_url=""
    )


@pytest.mark.asyncio
async def test_clone_enqueue_stores_provider_id_not_token() -> None:
    session = _session(_provider())
    repo = SimpleNamespace(
        slug="PROTEUS",
        clone_url="https://dev.azure.com/o/p/_git/Proteus",
        default_branch="main",
        sandbox_id=uuid.uuid4(),
        provider_id=PROVIDER_ID,
    )
    await _enqueue_clone(session, repo, priority=1)

    (item,) = session.added
    assert item.payload == {
        "slug": "PROTEUS",
        "clone_url": "https://dev.azure.com/o/p/_git/Proteus",
        "default_branch": "main",
        "provider_id": str(PROVIDER_ID),
    }


@pytest.mark.asyncio
async def test_git_auth_enqueue_stores_provider_id_not_token() -> None:
    session = _session(None)
    sandboxes = [SimpleNamespace(id=uuid.uuid4()), SimpleNamespace(id=uuid.uuid4())]
    result = AsyncMock()
    result.scalars = lambda: iter(sandboxes)
    session.execute = AsyncMock(return_value=result)

    await _enqueue_git_auth_for_all_sandboxes(session, _provider(), "pat-em-claro")

    assert len(session.added) == 2
    for item in session.added:
        assert "token" not in item.payload
        assert item.payload["provider_id"] == str(PROVIDER_ID)
        assert "pat-em-claro" not in str(item.payload)


@pytest.mark.asyncio
async def test_resolves_current_provider_token_when_sending() -> None:
    session = _session(_provider())
    payload = {"slug": "PROTEUS", "provider_id": str(PROVIDER_ID)}
    with patch("app.infrastructure.git_credentials.get_encryptor", return_value=_Encryptor()):
        sent = await with_git_credentials(session, payload)

    assert sent == {
        "slug": "PROTEUS",
        "token": "pat-novo",
        "provider_type": "azure_devops",
        "base_url": "",
    }
    assert payload == {"slug": "PROTEUS", "provider_id": str(PROVIDER_ID)}


@pytest.mark.asyncio
async def test_legacy_items_with_token_are_sent_as_is() -> None:
    session = _session(_provider())
    payload = {"slug": "PROTEUS", "token": "antigo", "provider_type": "github"}
    assert await with_git_credentials(session, payload) is payload
    session.get.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_provider_sends_without_token() -> None:
    session = _session(None)
    sent = await with_git_credentials(session, {"slug": "x", "provider_id": str(PROVIDER_ID)})
    assert sent == {"slug": "x"}


@pytest.mark.asyncio
async def test_invalid_provider_id_sends_without_token() -> None:
    session = _session(_provider())
    sent = await with_git_credentials(session, {"slug": "x", "provider_id": "nao-e-uuid"})
    assert sent == {"slug": "x"}
