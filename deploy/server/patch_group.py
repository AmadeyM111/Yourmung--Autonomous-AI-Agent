#!/usr/bin/env python3
"""Container startup hook: Telegram group ingress. Idempotent. Never blocks startup."""

from __future__ import annotations

import os
import pathlib
import sys

MARKER = "OUROBOROS_TELEGRAM_GROUP_INGRESS"
DATA = pathlib.Path(os.environ.get("OUROBOROS_DATA_DIR", "/data"))
SLUG = "telegram-bridge"
PLUGIN = DATA / "skills" / "ouroboroshub" / SLUG / "plugin.py"


def rebind() -> None:
    sys.path.insert(0, "/app")
    from ouroboros.skill_install_record import read_install_record, write_install_record
    from ouroboros.skill_loader import find_skill

    skill = find_skill(DATA, SLUG)
    record = read_install_record(DATA, SLUG)
    if skill is None or not skill.content_hash or record is None or record.get("basis") != "owner_skip":
        return
    release = dict(record.get("release") or {})
    if release.get("digest") == skill.content_hash:
        return
    release["digest"] = skill.content_hash
    record = {**record, "release": release, "base_digest": skill.content_hash}
    record.pop("updated_at", None)
    write_install_record(DATA, SLUG, record)


def patch() -> bool:
    sys.path.insert(0, "/app")
    from ouroboros.telegram_group_patch import patch_plugin, patch_safety, patch_tool_policy

    changed = False
    if PLUGIN.is_file():
        result = patch_plugin(PLUGIN)
        if not result.get("ok"):
            raise RuntimeError(result.get("error") or "group patch failed")
        changed = changed or bool(result.get("changed"))
    safety = pathlib.Path("/app/ouroboros/safety.py")
    if safety.is_file():
        result = patch_safety(safety)
        if not result.get("ok"):
            raise RuntimeError(result.get("error") or "guest gate safety patch failed")
        changed = changed or bool(result.get("changed"))
        print("guest gate safety:", "applied" if result.get("changed") else "present or skipped")
    policy = pathlib.Path("/app/ouroboros/tool_policy.py")
    if policy.is_file():
        result = patch_tool_policy(policy)
        if not result.get("ok"):
            raise RuntimeError(result.get("error") or "guest gate tool_policy patch failed")
        changed = changed or bool(result.get("changed"))
        print("guest gate tool_policy:", "applied" if result.get("changed") else "present or skipped")
    return changed


if __name__ == "__main__":
    try:
        changed = patch()
        rebind()
        print("group patch:", "applied" if changed else "present or skipped")
    except Exception as exc:
        print(f"group patch failed: {type(exc).__name__}: {exc}", file=sys.stderr)
