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
            items = [{k: self.task[k] for k in ("id", "title", "description")}]
            data = {"items": [] if self.task["status"] == "review" else items,
                    "page": 1, "page_size": 50, "has_next": False}
        else:
            assert arguments["task_id"] == self.task["id"]
            if name == CLAIM:
                assert self.task["status"] in ("todo", "in_progress")
                self.task["status"] = "in_progress"
            else:
                assert name == SUBMIT and self.task["status"] == "in_progress"
                self.comments.append(arguments["result"])
                self.task["status"] = "review"
            data = {k: self.task[k] for k in ("id", "status")}
        return SimpleNamespace(isError=False, structuredContent=data)


def test_one_result_no_duplicate():
    api = Tracker()
    model = AsyncMock(return_value="План работы")
    assert asyncio.run(cycle(api, model)) == "review"
    assert asyncio.run(cycle(api, model)) == "idle"
    assert api.comments == ["План работы"]
    assert api.calls == [QUEUE, CLAIM, SUBMIT, QUEUE]
    model.assert_awaited_once_with({"title": "Подготовить план", "description": "Три пункта"})


def test_resume_claim_after_interruption():
    api = Tracker()
    api.task["status"] = "in_progress"
    assert asyncio.run(cycle(api, AsyncMock(return_value="Готовый план"))) == "review"
    assert api.comments == ["Готовый план"]


def test_response_lost_after_commit():
    api = Tracker()
    original = api.call_tool

    async def lost(name, arguments):
        response = await original(name, arguments)
        if name == SUBMIT:
            raise TimeoutError
        return response

    api.call_tool = lost
    model = AsyncMock(return_value="План работы")
    with pytest.raises(TimeoutError):
        asyncio.run(cycle(api, model))
    assert asyncio.run(cycle(api, model)) == "idle"
    assert api.comments == ["План работы"]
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


def test_mcp_sdk_roundtrip():
    from mcp.server.fastmcp import FastMCP
    from mcp.shared.memory import create_connected_server_and_client_session

    server = FastMCP("GTrack test")
    item = {"id": str(uuid4()), "title": "План", "description": "На неделю"}
    comments = []

    @server.tool()
    def list_agent_tasks() -> dict:
        return {"items": [] if comments else [item], "page": 1, "page_size": 50, "has_next": False}

    @server.tool()
    def claim_agent_task(task_id: str) -> dict:
        assert task_id == item["id"]
        return {"id": task_id, "status": "in_progress"}

    @server.tool()
    def submit_agent_result(task_id: str, result: str) -> dict:
        assert task_id == item["id"]
        comments.append(result)
        return {"id": task_id, "status": "review"}

    async def run():
        async with create_connected_server_and_client_session(server) as session:
            model = AsyncMock(return_value="План на неделю")
            assert await cycle(session, model) == "review"
            assert await cycle(session, model) == "idle"
            assert comments == ["План на неделю"]

    asyncio.run(run())
