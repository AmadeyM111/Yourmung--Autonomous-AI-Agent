"""Guest privilege for Telegram group tasks. Name is address, not authority."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

GUEST_ALLOWED_TOOLS = frozenset({"web_search"})

GUEST_BLOCK_RU = (
    "Это могу сделать только хозяину в личке. "
    "В группе отвечаю словами, поиском и счётом."
)


def _is_group_meta(meta: Dict[str, Any], transport: Dict[str, Any]) -> bool:
    source = str(meta.get("source") or "").strip().lower()
    surface = str(transport.get("surface") or "").strip().lower()
    return source == "telegram_group" or surface == "group"


def privilege_of(ctx: Any) -> str:
    meta = getattr(ctx, "task_metadata", None) if ctx is not None else None
    if not isinstance(meta, dict):
        meta = {}
    transport = meta.get("transport") if isinstance(meta.get("transport"), dict) else {}
    text = str(meta.get("privilege") or "").strip().lower()
    if text in {"guest", "owner"}:
        return text
    text = str(transport.get("privilege") or "").strip().lower()
    if text in {"guest", "owner"}:
        return text
    if _is_group_meta(meta, transport):
        return "guest"
    return ""


def is_guest(ctx: Any) -> bool:
    return privilege_of(ctx) == "guest"


def guest_tool_allowed(name: str) -> bool:
    tool = str(name or "").strip()
    if not tool:
        return False
    if tool.startswith("mcp_"):
        return False
    return tool in GUEST_ALLOWED_TOOLS


def filter_schemas(schemas: List[Dict[str, Any]], ctx: Any) -> List[Dict[str, Any]]:
    if not is_guest(ctx):
        return list(schemas or [])
    out: List[Dict[str, Any]] = []
    for schema in schemas or []:
        if not isinstance(schema, dict):
            continue
        fn = schema.get("function") if isinstance(schema.get("function"), dict) else {}
        name = str(fn.get("name") or schema.get("name") or "")
        if guest_tool_allowed(name):
            out.append(schema)
    return out


def gate(tool_name: str, arguments: Dict[str, Any] | None, ctx: Any) -> Tuple[Optional[bool], str]:
    """Return ``(None, "")`` when this is not a guest task."""
    if not is_guest(ctx):
        return None, ""
    if guest_tool_allowed(tool_name):
        return True, ""
    return False, GUEST_BLOCK_RU
