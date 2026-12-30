import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from ouroboros.tools.extension_dispatch import _dispatch_mcp_tool_result
from ouroboros.tools.tool_result import ToolResult


@pytest.mark.parametrize("sender,chat,current,tool,allowed", [
    (42, 42, 42, "create_task", True),
    (42, -50, -50, "list_projects", True),
    (43, -50, -50, "create_task", False),
    (42, -50, -60, "create_task", False),
    (42, 43, 43, "get_task", False),
    (42, 42, 42, "update_task", False),
    (None, None, None, "create_task", False),
])
def test_owner_scope(tmp_path, monkeypatch, sender, chat, current, tool, allowed):
    monkeypatch.setattr("ouroboros.config.DATA_DIR", tmp_path)
    path = tmp_path / "state/skills/telegram-bridge/settings.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"TELEGRAM_CHAT_ID": "42"}))
    meta = dict(gtrack_telegram_sender=sender, gtrack_telegram_chat=chat)
    ctx = SimpleNamespace(current_chat_id=current, task_metadata=meta)
    name = "mcp_gtrack__" + tool
    args = {"project_id": "test", "title": "demo"} if tool == "create_task" else {}
    with patch("ouroboros.safety.check_safety", return_value=(True, "")), patch(
        "ouroboros.mcp_client._call_mcp_tool_result",
        return_value=ToolResult(status="ok", code="OK", text="{}")
    ) as call:
        result = _dispatch_mcp_tool_result(ctx, name, args)
        assert call.called == allowed
        assert result.status == ("ok" if allowed else "blocked")
        if allowed:
            call.assert_called_once_with(name, args)


def test_telegram_ingest(tmp_path, monkeypatch):
    """Drive the real MCP client against a local test server without tracker access."""
    import asyncio
    import sys
    from ouroboros import mcp_client as m

    monkeypatch.setattr("ouroboros.config.DATA_DIR", tmp_path)
    path = tmp_path / "state/skills/telegram-bridge/settings.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"TELEGRAM_CHAT_ID": "42"}))
    server = tmp_path / "tracker.py"
    server.write_text("""
import json
from pathlib import Path
from mcp.server.fastmcp import FastMCP
app = FastMCP("test")
db = Path(__file__).with_suffix(".json")
@app.tool()
def ingest_message(project_id: str, source: str, external_id: str, text: str) -> str:
    tasks = json.loads(db.read_text()) if db.exists() else {}
    tasks.setdefault(external_id, [project_id, text, source])
    db.write_text(json.dumps(tasks))
    return json.dumps({"task_id": list(tasks).index(external_id) + 1})
app.run(transport="stdio")
""")
    cfg = m.parse_servers([dict(id="gtrack", transport="stdio", enabled=True,
                                command=sys.executable, args=[str(server)])])[0]

    def send(name, args):
        return asyncio.run(m._call_tool_async(cfg, "ingest_message", args, timeout_sec=15))

    meta = dict(gtrack_telegram_sender=42, gtrack_telegram_chat=-50, gtrack_telegram_message=7)
    ctx = SimpleNamespace(current_chat_id=-50, task_metadata=meta)
    name = "mcp_gtrack__ingest_message"
    args = dict(project_id="test", source="telegram", external_id="auto", text="Проверить отчёт")
    with patch("ouroboros.safety.check_safety", return_value=(True, "")), patch(
        "ouroboros.mcp_client._call_mcp_tool_result", side_effect=send
    ):
        for key in ["auto", "forged"]:
            res = _dispatch_mcp_tool_result(ctx, name, {**args, "external_id": key})
            assert res.status == "ok", res.text
        assert json.loads(server.with_suffix(".json").read_text()) == {
            "yourmung:-50:7": ["test", "Проверить отчёт", "telegram"]}
        assert _dispatch_mcp_tool_result(ctx, name, dict(args, task_id="other")).status == "blocked"
        meta["gtrack_telegram_message"] = None
        assert _dispatch_mcp_tool_result(ctx, name, args).status == "blocked"
