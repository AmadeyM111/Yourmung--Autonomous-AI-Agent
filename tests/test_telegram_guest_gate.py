from __future__ import annotations

from types import SimpleNamespace

from ouroboros.safety import check_safety
from ouroboros.telegram_guest_gate import filter_schemas, gate, guest_tool_allowed, is_guest
from ouroboros.tool_policy import initial_tool_schemas


class _GuestCtx:
    task_metadata = {"privilege": "guest", "source": "telegram_group"}


class _OwnerCtx:
    task_metadata = {"privilege": "owner", "source": "telegram_group"}


def test_guest_allows_search_only():
    assert guest_tool_allowed("web_search")
    assert not guest_tool_allowed("read_file")
    assert not guest_tool_allowed("run_command")
    assert not guest_tool_allowed("mcp_gtrack__create_task")
    assert not guest_tool_allowed("update_scratchpad")
    assert not guest_tool_allowed("enable_tools")


def test_gate_blocks_guest_tracker_and_files():
    ok, msg = gate("mcp_gtrack__create_task", {}, _GuestCtx())
    assert ok is False
    assert "хозяину" in msg
    ok, msg = gate("read_file", {"path": "memory/identity.md"}, _GuestCtx())
    assert ok is False
    allowed, _ = gate("web_search", {"query": "x"}, _GuestCtx())
    assert allowed is True
    skip, _ = gate("read_file", {"path": "x"}, _OwnerCtx())
    assert skip is None
    skip, _ = gate("read_file", {"path": "x"}, None)
    assert skip is None


def test_check_safety_blocks_guest_before_skip_policy():
    ok, msg = check_safety("read_file", {"path": "README.md"}, ctx=_GuestCtx())
    assert ok is False
    assert "хозяину" in msg
    ok, msg = check_safety("read_file", {"path": "README.md"})
    assert ok is True


def test_filter_schemas_hides_gtrack():
    schemas = [
        {"type": "function", "function": {"name": "web_search"}},
        {"type": "function", "function": {"name": "mcp_gtrack__create_task"}},
        {"type": "function", "function": {"name": "run_command"}},
    ]
    guest = filter_schemas(schemas, _GuestCtx())
    assert [s["function"]["name"] for s in guest] == ["web_search"]
    owner = filter_schemas(schemas, _OwnerCtx())
    assert len(owner) == 3


def test_initial_tool_schemas_honors_guest_ctx():
    class _Reg:
        _ctx = _GuestCtx()

        def schemas(self, core_only=False):
            return [
                {"type": "function", "function": {"name": "web_search"}},
                {"type": "function", "function": {"name": "read_file"}},
            ]

    names = [s["function"]["name"] for s in initial_tool_schemas(_Reg())]
    assert names == ["web_search"]


def test_is_guest():
    assert is_guest(_GuestCtx())
    assert not is_guest(_OwnerCtx())
    assert not is_guest(SimpleNamespace(task_metadata={}))


def test_group_without_privilege_is_guest():
    ctx = SimpleNamespace(task_metadata={"source": "telegram_group"})
    assert is_guest(ctx)
    ok, msg = gate("read_file", {"path": "x"}, ctx)
    assert ok is False
    assert "хозяину" in msg
