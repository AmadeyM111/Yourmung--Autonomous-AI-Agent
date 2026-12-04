"""Patch the live Telegram bridge for group ingress. Idempotent."""

from __future__ import annotations

import pathlib
from typing import Any, Dict

MARKER = "OUROBOROS_TELEGRAM_GROUP_INGRESS"

_AUTH_OLD = """                    authorized_chat = await _authorized_owner(api, client, update, pinned_chat, lang)
                    if not authorized_chat:
                        continue
"""
_AUTH_NEW = """                    if await _handle_group_update(api, client, update, pinned_chat, lang):
                        continue  # OUROBOROS_TELEGRAM_GROUP_INGRESS

                    authorized_chat = await _authorized_owner(api, client, update, pinned_chat, lang)
                    if not authorized_chat:
                        continue
"""

_TEXT_OLD = """    text = str(message.get("text") or message.get("caption") or "").strip()
    caption = str(message.get("caption") or "").strip()
"""
_TEXT_NEW = """    text = str(message.get("text") or message.get("caption") or "").strip()
    caption = str(message.get("caption") or "").strip()
    if await _handle_group_owner_command(api, client, chat_id, text, lang):
        return  # OUROBOROS_TELEGRAM_GROUP_INGRESS
"""

_TARGET_OLD = """def _target_chat(settings: Dict[str, Any], event: Dict[str, Any]) -> int:
    mirror_mode = str(settings.get("TELEGRAM_MIRROR_MODE") or "all").strip().lower()
    configured = str(settings.get("TELEGRAM_CHAT_ID") or "").strip()
    if configured:
"""
_TARGET_NEW = """def _target_chat(settings: Dict[str, Any], event: Dict[str, Any]) -> int:
    transport = event.get("transport") if isinstance(event.get("transport"), dict) else {}
    if transport.get("kind") == "telegram":  # OUROBOROS_TELEGRAM_GROUP_INGRESS
        try:
            conv = int(transport.get("conversation_id") or 0)
        except (TypeError, ValueError):
            conv = 0
        if conv:
            return conv
    mirror_mode = str(settings.get("TELEGRAM_MIRROR_MODE") or "all").strip().lower()
    configured = str(settings.get("TELEGRAM_CHAT_ID") or "").strip()
    if configured:
"""

_OUT_OLD = """            chat_id = _target_chat(local_settings, event)
            if not chat_id:
                return
"""
_OUT_NEW = """            chat_id = _target_chat(local_settings, event)
            if not chat_id:
                return
            if int(chat_id) < 0 and (
                event.get("is_progress") or str(event.get("subagent_event") or "").strip()
            ):
                return  # OUROBOROS_TELEGRAM_GROUP_INGRESS
"""

_CLIENT_OLD = """            client = _telegram_client(api, event, chat_id)
            lang = telegram_i18n.language()
"""
_CLIENT_NEW = """            client = _telegram_client(api, event, chat_id)
            lang = telegram_i18n.language()
            if int(chat_id) < 0:  # OUROBOROS_TELEGRAM_GROUP_INGRESS
                _tr = event.get("transport") if isinstance(event.get("transport"), dict) else {}
                try:
                    _reply_id = int(_tr.get("reply_to_message_id") or 0)
                except (TypeError, ValueError):
                    _reply_id = 0
                if _reply_id and not int(getattr(client, "reply_to_message_id", 0) or 0):
                    client.reply_to_message_id = _reply_id
"""

_GETME_OLD = """    await client.call("getMe")
"""
_GETME_NEW = """    _me = await client.call("getMe")  # OUROBOROS_TELEGRAM_GROUP_INGRESS
    try:
        from ouroboros.telegram_group import load_state, remember_bot, save_state
        _gpath = _state_file(api, "telegram_group_state.json")
        _gstate = load_state(_gpath)
        remember_bot(_gstate, _me if isinstance(_me, dict) else {})
        save_state(_gpath, _gstate)
    except Exception:
        pass
"""

_HELPERS = r'''
# OUROBOROS_TELEGRAM_GROUP_INGRESS
async def _handle_group_owner_command(api, client, chat_id: int, text: str, lang: str) -> bool:
    try:
        from ouroboros.telegram_group import (
            add_alias,
            load_state,
            names_report,
            parse_group_allow_command,
            parse_names_command,
            save_state,
        )
        from .scripts.telegram_settings import merge_settings
    except Exception:
        return False
    names = parse_names_command(text)
    if names:  # OUROBOROS_TELEGRAM_NAMES
        path = _state_file(api, "telegram_group_state.json")
        state = load_state(path)
        if names.get("action") == "add" and names.get("alias"):
            add_alias(state, names["alias"])
            save_state(path, state)
            notice = f"Добавил имя «{names['alias']}».\n" + names_report(state)
        else:
            notice = names_report(state)
        try:
            await client.send_message(int(chat_id), notice)
        except Exception:
            pass
        return True
    group_id = parse_group_allow_command(text)
    if not group_id:
        return False
    settings = _load_settings(api)
    current = str(settings.get("TELEGRAM_GROUP_IDS") or "").strip()
    parts = [p for p in current.replace(";", ",").split(",") if p.strip()]
    if group_id not in {p.strip() for p in parts}:
        parts.append(group_id)
    merge_settings(pathlib.Path(api.get_state_dir()), {"TELEGRAM_GROUP_IDS": ",".join(parts)})
    notice = f"Группа {group_id} в белом списке. Напиши в ней «Юрмунг»."
    try:
        await client.send_message(int(chat_id), notice)
    except Exception:
        pass
    return True


async def _handle_group_update(api, client, update, pinned_chat: str, lang: str) -> bool:
    message = update.get("message") or {}
    callback = update.get("callback_query") or {}
    chat = (message.get("chat") or (callback.get("message") or {}).get("chat") or {})
    try:
        from ouroboros.telegram_group import (
            decide_group_update,
            is_group_chat,
            load_state,
            mark_replied,
            save_state,
        )
    except Exception:
        return False
    if not is_group_chat(chat):
        return False
    if callback:
        return True
    if not message:
        return True
    sender = message.get("from") or {}
    if sender.get("is_bot"):
        return True
    try:
        owner_id = int(pinned_chat or 0)
    except (TypeError, ValueError):
        owner_id = 0
    path = _state_file(api, "telegram_group_state.json")
    state = load_state(path)
    settings = _load_settings(api)
    body = str(message.get("text") or message.get("caption") or "").strip()
    inbound = None
    try:
        inbound = telegram_inbound.inbound_file(message)
    except Exception:
        inbound = None
    if inbound and inbound.get("kind") in ("voice", "audio") and not inbound.get("refusal"):
        parked = None
        try:
            parked = await telegram_inbound.park_inbound_file(api, client, inbound)
            voice_text = await _voice_to_text(api, parked.spec["path"])
            try:  # OUROBOROS_TELEGRAM_GROUP_STT_EVENT
                from ouroboros.utils import utc_now_iso
                _log = pathlib.Path(__import__("os").environ.get("OUROBOROS_DATA_DIR", "/data")) / "logs" / "events.jsonl"
                _log.parent.mkdir(parents=True, exist_ok=True)
                import json as _json
                with _log.open("a", encoding="utf-8") as _fh:
                    _fh.write(_json.dumps({"ts": utc_now_iso(), "type": "telegram_stt", "ok": bool(voice_text), "is_error": not bool(voice_text), "source": "telegram_group_voice"}) + "\\n")
            except Exception:
                pass
        except Exception:
            voice_text = ""
        finally:
            if parked is not None:
                try:
                    parked.cleanup()
                except Exception:
                    pass
        if voice_text:
            body = (body + "\n" if body else "") + voice_text
        elif not body:
            save_state(path, state)
            return True
    decision = decide_group_update(
        message,
        settings,
        state,
        owner_id=owner_id,
        text=body,
    )
    if decision.action == "owner_hint" and decision.notice and owner_id:
        try:
            await client.send_message(owner_id, decision.notice)
        except Exception:
            pass
        save_state(path, state)
        return True
    if decision.action == "limited" and decision.notice:
        try:
            await client.send_message(decision.telegram_id, decision.notice, disable_notification=True)
        except Exception:
            pass
        save_state(path, state)
        return True
    if decision.action != "inject":
        save_state(path, state)
        return True
    sender_label = f"Telegram ({decision.sender_label})"
    try:
        await _inject(api, {
            **_owner_ingress_fields(api, decision.telegram_id, message, int(update.get("update_id") or 0)),
            "text": decision.prompt,
            "chat_id": decision.room_id,
            "user_id": decision.user_id,
            "source": "telegram",
            "sender_label": sender_label,
            "transport": {
                "kind": "telegram",
                "conversation_id": str(decision.telegram_id),
                "sender_label": sender_label,
                "surface": "group",
                "privilege": decision.privilege,
                "reply_to_message_id": decision.reply_to_message_id,
            },
            "task_metadata": {
                "source": "telegram_group",
                "privilege": decision.privilege,
                "telegram_chat_id": decision.telegram_id,
                "telegram_user_id": decision.user_id,
            },
            "image_base64": "",
            "image_mime": "",
            "image_caption": "",
        })
        mark_replied(state, decision.telegram_id, __import__("time").time())
    except Exception as exc:
        try:
            api.log("warning", f"Telegram group inject failed: {type(exc).__name__}")
        except Exception:
            pass
    save_state(path, state)
    return True


'''


_OWNER_CMD_OLD = """async def _handle_group_owner_command(api, client, chat_id: int, text: str, lang: str) -> bool:
    try:
        from ouroboros.telegram_group import parse_group_allow_command
        from .scripts.telegram_settings import merge_settings
    except Exception:
        return False
    group_id = parse_group_allow_command(text)
"""
_OWNER_CMD_NEW = """async def _handle_group_owner_command(api, client, chat_id: int, text: str, lang: str) -> bool:
    try:
        from ouroboros.telegram_group import (
            add_alias,
            load_state,
            names_report,
            parse_group_allow_command,
            parse_names_command,
            save_state,
        )
        from .scripts.telegram_settings import merge_settings
    except Exception:
        return False
    names = parse_names_command(text)
    if names:  # OUROBOROS_TELEGRAM_NAMES
        path = _state_file(api, "telegram_group_state.json")
        state = load_state(path)
        if names.get("action") == "add" and names.get("alias"):
            add_alias(state, names["alias"])
            save_state(path, state)
            notice = f"Добавил имя «{names['alias']}».\\n" + names_report(state)
        else:
            notice = names_report(state)
        try:
            await client.send_message(int(chat_id), notice)
        except Exception:
            pass
        return True
    group_id = parse_group_allow_command(text)
"""


_STT_LOG_OLD = '                _log = _stt_path.parent / "logs" / "events.jsonl"'
_STT_LOG_NEW = (
    '                _log = pathlib.Path(__import__("os").environ.get("OUROBOROS_DATA_DIR", "/data"))'
    ' / "logs" / "events.jsonl"  # OUROBOROS_TELEGRAM_STT_HOST_LOG'
)
_GROUP_VOICE_OLD = """            voice_text = await _voice_to_text(api, parked.spec["path"])
        except Exception:
            voice_text = ""
"""
_GROUP_VOICE_NEW = """            voice_text = await _voice_to_text(api, parked.spec["path"])
            try:  # OUROBOROS_TELEGRAM_GROUP_STT_EVENT
                from ouroboros.utils import utc_now_iso
                _log = pathlib.Path(__import__("os").environ.get("OUROBOROS_DATA_DIR", "/data")) / "logs" / "events.jsonl"
                _log.parent.mkdir(parents=True, exist_ok=True)
                import json as _json
                with _log.open("a", encoding="utf-8") as _fh:
                    _fh.write(_json.dumps({"ts": utc_now_iso(), "type": "telegram_stt", "ok": bool(voice_text), "is_error": not bool(voice_text), "source": "telegram_group_voice"}) + "\\n")
            except Exception:
                pass
        except Exception:
            voice_text = ""
"""


def _upgrade_stt(text: str) -> tuple[str, bool]:
    changed = False
    if "OUROBOROS_TELEGRAM_STT_HOST_LOG" not in text and _STT_LOG_OLD in text:
        text = text.replace(_STT_LOG_OLD, _STT_LOG_NEW, 1)
        changed = True
    if "OUROBOROS_TELEGRAM_GROUP_STT_EVENT" not in text and _GROUP_VOICE_OLD in text:
        text = text.replace(_GROUP_VOICE_OLD, _GROUP_VOICE_NEW, 1)
        changed = True
    return text, changed


def patch_plugin(plugin: pathlib.Path) -> Dict[str, Any]:
    original = plugin.read_text(encoding="utf-8")
    if MARKER in original and "_handle_group_update" in original and "transport.get(\"kind\") == \"telegram\"" in original:
        text, stt_changed = _upgrade_stt(original)
        if "OUROBOROS_TELEGRAM_NAMES" in text:
            if not stt_changed:
                return {"ok": True, "changed": False, "path": str(plugin)}
            compile(text, str(plugin), "exec")
            plugin.write_text(text, encoding="utf-8")
            return {"ok": True, "changed": True, "path": str(plugin)}
        if _OWNER_CMD_OLD not in original:
            return {"ok": False, "changed": False, "error": "group names helper snippet missing"}
        text = original.replace(_OWNER_CMD_OLD, _OWNER_CMD_NEW, 1)
        compile(text, str(plugin), "exec")
        plugin.write_text(text, encoding="utf-8")
        return {"ok": True, "changed": True, "path": str(plugin)}
    text = original
    replacements = (
        (_AUTH_OLD, _AUTH_NEW),
        (_TEXT_OLD, _TEXT_NEW),
        (_TARGET_OLD, _TARGET_NEW),
        (_OUT_OLD, _OUT_NEW),
        (_CLIENT_OLD, _CLIENT_NEW),
        (_GETME_OLD, _GETME_NEW),
    )
    for old, new in replacements:
        if old not in text:
            return {"ok": False, "changed": False, "error": f"group patch snippet missing: {old[:48]!r}"}
        if text.count(old) != 1:
            return {"ok": False, "changed": False, "error": f"group patch snippet not unique: {old[:48]!r}"}
        text = text.replace(old, new, 1)
    anchor = "async def _edit_panel("
    if anchor not in text:
        return {"ok": False, "changed": False, "error": "group patch: missing helper anchor"}
    if _HELPERS.strip() not in text:
        text = text.replace(anchor, _HELPERS + "async def _edit_panel(", 1)
    if MARKER not in text or "_handle_group_update" not in text:
        return {"ok": False, "changed": False, "error": "group patch verification failed"}
    compile(text, str(plugin), "exec")
    plugin.write_text(text, encoding="utf-8")
    return {"ok": True, "changed": text != original, "path": str(plugin)}


SAFETY_MARKER = "OUROBOROS_TELEGRAM_GUEST_GATE"
_SAFETY_GATE = """    try:  # OUROBOROS_TELEGRAM_GUEST_GATE
        from ouroboros.telegram_guest_gate import gate as _guest_gate
        _g_ok, _g_msg = _guest_gate(tool_name, arguments, ctx)
        if _g_ok is False:
            return False, _g_msg
    except Exception:
        pass
"""
_SAFETY_AFTER_OWNER = """    except Exception:
        pass
    declared = declared_policy if isinstance(declared_policy, str) else ""
"""
_SAFETY_AFTER_OWNER_SIMPLE = """    except Exception:
        pass
    policy = TOOL_POLICY.get(tool_name, DEFAULT_POLICY)
"""
_SAFETY_VANILLA = """    arguments = arguments or {}
    policy = TOOL_POLICY.get(tool_name, DEFAULT_POLICY)
"""


def patch_safety(path: pathlib.Path) -> Dict[str, Any]:
    original = path.read_text(encoding="utf-8")
    if SAFETY_MARKER in original:
        return {"ok": True, "changed": False, "path": str(path)}
    text = original
    if _SAFETY_AFTER_OWNER in text and text.count(_SAFETY_AFTER_OWNER) == 1:
        text = text.replace(_SAFETY_AFTER_OWNER, "    except Exception:\n        pass\n" + _SAFETY_GATE + "    declared = declared_policy if isinstance(declared_policy, str) else \"\"\n", 1)
    elif _SAFETY_AFTER_OWNER_SIMPLE in text and text.count(_SAFETY_AFTER_OWNER_SIMPLE) == 1:
        text = text.replace(_SAFETY_AFTER_OWNER_SIMPLE, "    except Exception:\n        pass\n" + _SAFETY_GATE + "    policy = TOOL_POLICY.get(tool_name, DEFAULT_POLICY)\n", 1)
    elif _SAFETY_VANILLA in text and text.count(_SAFETY_VANILLA) == 1:
        text = text.replace(_SAFETY_VANILLA, "    arguments = arguments or {}\n" + _SAFETY_GATE + "    policy = TOOL_POLICY.get(tool_name, DEFAULT_POLICY)\n", 1)
    else:
        return {"ok": False, "changed": False, "error": "guest gate safety snippet missing"}
    compile(text, str(path), "exec")
    path.write_text(text, encoding="utf-8")
    return {"ok": True, "changed": True, "path": str(path)}


TOOL_POLICY_MARKER = "OUROBOROS_TELEGRAM_GUEST_GATE"
_TOOL_POLICY_OLD = """    on_demand = getattr(registry, "on_demand_schema_names", frozenset)()
    requested = set(_schema_names(schema_names))
    return [schema for schema in select_tool_schemas(registry.schemas(), context_mode=context_mode,
                                                     schema_names=schema_names).schemas
            if schema["function"]["name"] not in on_demand or schema["function"]["name"] in requested]
"""
_TOOL_POLICY_NEW = """    on_demand = getattr(registry, "on_demand_schema_names", frozenset)()
    requested = set(_schema_names(schema_names))
    schemas = [schema for schema in select_tool_schemas(registry.schemas(), context_mode=context_mode,
                                                     schema_names=schema_names).schemas
            if schema["function"]["name"] not in on_demand or schema["function"]["name"] in requested]
    try:  # OUROBOROS_TELEGRAM_GUEST_GATE
        from ouroboros.telegram_guest_gate import filter_schemas
        schemas = filter_schemas(schemas, getattr(registry, "_ctx", None))
    except Exception:
        pass
    return schemas
"""
_TOOL_POLICY_LOCAL = """    return registry.schemas()
"""
_TOOL_POLICY_LOCAL_NEW = """    schemas = registry.schemas()
    try:  # OUROBOROS_TELEGRAM_GUEST_GATE
        from ouroboros.telegram_guest_gate import filter_schemas
        schemas = filter_schemas(schemas, getattr(registry, "_ctx", None))
    except Exception:
        pass
    return schemas
"""


def patch_tool_policy(path: pathlib.Path) -> Dict[str, Any]:
    original = path.read_text(encoding="utf-8")
    if TOOL_POLICY_MARKER in original:
        return {"ok": True, "changed": False, "path": str(path)}
    if original.count(_TOOL_POLICY_OLD) == 1:
        text = original.replace(_TOOL_POLICY_OLD, _TOOL_POLICY_NEW, 1)
    elif original.count(_TOOL_POLICY_LOCAL) == 1:
        text = original.replace(_TOOL_POLICY_LOCAL, _TOOL_POLICY_LOCAL_NEW, 1)
    else:
        return {"ok": False, "changed": False, "error": "guest gate tool_policy snippet missing"}
    compile(text, str(path), "exec")
    path.write_text(text, encoding="utf-8")
    return {"ok": True, "changed": True, "path": str(path)}


__all__ = ["MARKER", "patch_plugin", "patch_safety", "patch_tool_policy"]
