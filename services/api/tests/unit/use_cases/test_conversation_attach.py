"""Reabrir o andamento de uma execução: repassa eventos e não grava mensagens."""

import json
import uuid
from collections.abc import Generator
from typing import Any

import pytest
from app.application.use_cases.conversations import CreateConversation, StreamMessage

from tests.conftest import InMemoryConversationRepository, InMemoryMessageRepository
from tests.unit.use_cases.streaming_fakes import _EventAgent, _json_payloads

_EVENTS = [
    {"type": "text", "content": "parcial", "cursor": 7},
    {"type": "done", "model_used": "azure/claude-opus-5-5", "cursor": 8},
]


class _AttachAgent(_EventAgent):
    def __init__(self) -> None:
        super().__init__(_EVENTS)
        self.attached: list[tuple[str, int | None]] = []

    def attach(self, conversation_id: str, cursor: int | None = None) -> Generator[str]:
        self.attached.append((conversation_id, cursor))
        for event in _EVENTS:
            yield f"data: {json.dumps(event)}\n\n"


@pytest.fixture
def repos() -> tuple[InMemoryConversationRepository, InMemoryMessageRepository]:
    return InMemoryConversationRepository(), InMemoryMessageRepository()


async def test_attach_relays_events_without_saving(repos: Any) -> None:
    conv_repo, msg_repo = repos
    user_id = uuid.uuid4()
    conv = await CreateConversation(conv_repo).execute(user_id, "Chat")
    agent = _AttachAgent()

    stream = await StreamMessage(conv_repo, msg_repo, agent).attach(conv.id, user_id, 6)
    payloads = _json_payloads([c async for c in stream])

    assert agent.attached == [(str(conv.id), 6)]
    assert [p["type"] for p in payloads if p["type"] != "status"] == ["text", "done"]
    assert await msg_repo.list_by_conversation(conv.id) == []


async def test_attach_rejects_conversation_of_another_user(repos: Any) -> None:
    conv_repo, msg_repo = repos
    conv = await CreateConversation(conv_repo).execute(uuid.uuid4(), "Chat")

    with pytest.raises(LookupError):
        await StreamMessage(conv_repo, msg_repo, _AttachAgent()).attach(conv.id, uuid.uuid4())


async def test_reconnect_with_cursor_does_not_save_partial_answer(repos: Any) -> None:
    conv_repo, msg_repo = repos
    user_id = uuid.uuid4()
    conv = await CreateConversation(conv_repo).execute(user_id, "Chat")

    stream = await StreamMessage(conv_repo, msg_repo, _EventAgent(_EVENTS)).execute(
        conv.id, user_id, "", cursor=6
    )
    _ = [c async for c in stream]

    assert await msg_repo.list_by_conversation(conv.id) == []


async def test_port_default_attach_yields_nothing() -> None:
    assert list(_EventAgent([]).attach("conv")) == []
