import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from scripts.gtrack_executor import CLAIM, QUEUE, SUBMIT, cycle


class Tracker:
    def __init__(self):
        self.task = dict(id=str(uuid4()), title="Подготовить план", description="Три пункта", status="todo")
        self.calls = []
        self.comments = []

    async def call_tool(self, name, arguments):
        self.calls.append(name)
        if name == QUEUE:
            data = {"items": [dict(self.task)]}
        else:
            assert arguments["task_id"] == self.task["id"]
            if name == CLAIM:
                assert self.task["status"] == "todo"
                self.task["status"] = "in_progress"
            else:
                assert name == SUBMIT and self.task["status"] == "in_progress"
                self.comments.append(arguments["result"])
                self.task["status"] = "review"
            data = dict(self.task)
        return SimpleNamespace(isError=False, structuredContent=data)


def test_one_result_no_duplicate():
    api = Tracker()
    model = AsyncMock(return_value="План работы")
    assert asyncio.run(cycle(api, model)) == "review"
    assert asyncio.run(cycle(api, model)) == "idle"
    assert api.comments == ["План работы"]
    assert api.calls == [QUEUE, CLAIM, SUBMIT, QUEUE]
    model.assert_awaited_once()


def test_no_execution_after_lost_claim():
    api = Tracker()
    original = api.call_tool

    async def refused(name, arguments):
        if name == CLAIM:
            return SimpleNamespace(isError=True)
        return await original(name, arguments)

    api.call_tool = refused
    model = AsyncMock()
    with pytest.raises(RuntimeError):
        asyncio.run(cycle(api, model))
    model.assert_not_awaited()
    assert not api.comments


def test_private_error_not_sent():
    api = Tracker()
    model = AsyncMock(side_effect=RuntimeError("private diagnostic"))
    assert asyncio.run(cycle(api, model)) == "needs_help"
    assert "private" not in api.comments[0]


def test_key_input():
    from io import StringIO
    from scripts.gtrack_executor import read_token
    fake = "gtrk_" + "A" * 43
    assert read_token(StringIO(fake + ".\n")) == fake
    assert read_token(StringIO(fake)) == fake
    with pytest.raises(ValueError):
        read_token(StringIO(fake + "B"))
