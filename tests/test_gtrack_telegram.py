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
