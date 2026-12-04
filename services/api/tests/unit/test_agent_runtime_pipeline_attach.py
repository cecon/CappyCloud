"""Pipeline.attach e reconexão de pipe() sem task ativa não disparam outra execução."""

from __future__ import annotations

import importlib
import json
import sys
import types
from pathlib import Path

from tests.unit.agent_runtime_test_loader import ROOT

for _name in ("openclaude_pb2", "openclaude_pb2_grpc"):
    sys.modules.setdefault(_name, types.ModuleType(_name))
sys.path.insert(0, str(Path(ROOT) / "services"))
_pipeline_mod = importlib.import_module("cappycloud_agent.cappycloud_pipeline")


class _Dispatcher:
    def __init__(self, task_id: str | None) -> None:
        self.task_id = task_id
        self.dispatched = False

    async def get_active_task_id(self, conversation_id: str) -> str | None:
        return self.task_id

    async def dispatch(self, **_kwargs: object) -> str:
        self.dispatched = True
        return "nova"


def _pipeline(task_id: str | None) -> tuple[object, _Dispatcher, list[tuple[str, int | None]]]:
    pipeline = _pipeline_mod.Pipeline.__new__(_pipeline_mod.Pipeline)
    dispatcher = _Dispatcher(task_id)
    streamed: list[tuple[str, int | None]] = []
    pipeline._dispatcher = dispatcher

    def run(coro, timeout: float = 120):
        try:
            coro.send(None)
        except StopIteration as stop:
            return stop.value
        raise AssertionError("corrotina não terminou")

    def stream_events(task: str, cursor: int | None, **_kw: object):
        streamed.append((task, cursor))
        yield 'data: {"type": "done"}\n\n'

    pipeline._run = run
    pipeline._stream_events = stream_events
    return pipeline, dispatcher, streamed


def test_attach_streams_active_task_from_cursor() -> None:
    pipeline, dispatcher, streamed = _pipeline("t1")
    assert list(pipeline.attach("conv", 5)) == ['data: {"type": "done"}\n\n']
    assert streamed == [("t1", 5)]
    assert not dispatcher.dispatched


def test_attach_without_active_task_yields_nothing() -> None:
    pipeline, _dispatcher, streamed = _pipeline(None)
    assert list(pipeline.attach("conv", 0)) == []
    assert streamed == []


def test_reconnect_after_task_finished_does_not_redispatch() -> None:
    pipeline, dispatcher, _streamed = _pipeline(None)
    chunks = list(pipeline.pipe("pergunta", "m", [], {"conversation_id": "conv", "cursor": 9}))
    types = [json.loads(c[6:])["type"] for c in chunks if c.startswith("data: ")]
    assert types[-1] == "done"
    assert not dispatcher.dispatched
