"""Telegram group ingress. Name is address, not authority.

Phase 2: whitelist, address detector, follow-up window, unaddressed buffer,
rate limits. The host chat_id for a group is a small positive room id;
the Telegram group id stays in transport.conversation_id.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set

from ouroboros.telegram_names import DEFAULT_ALIASES, addressing_hit, load_aliases

GROUP_TYPES = frozenset({"group", "supergroup"})
DEFAULT_FOLLOWUP_SEC = 240
DEFAULT_BUFFER = 20
DEFAULT_MAX_PER_HOUR = 20
DEFAULT_DAILY_BUDGET = 2.0
FIRST_ROOM_ID = 2

_GROUP_ID_RE = re.compile(r"-100\d{6,}|-\d{6,}")
_MENTION_RE = re.compile(r"@([A-Za-z0-9_]{5,})")

GUEST_RULES_RU = (
    "Ответь в группе коротко, репликой. Можно искать и считать. "
    "Нельзя: файлы, шелл, GTrack, бюджет, память хозяина, panic. "
    "Не показывай цены, модели и внутренности. "
    "Если работа долгая — сначала напиши, что взял, потом результат."
)
OWNER_RULES_RU = (
    "Это хозяин в групповом чате команды. Ответь в группе коротко, репликой. "
    "Не показывай цены, модели и внутренности."
)


@dataclass
class GroupDecision:
    action: str
    reason: str = ""
    privilege: str = "guest"
    room_id: int = 0
    telegram_id: int = 0
    user_id: int = 0
    text: str = ""
    prompt: str = ""
    reply_to_message_id: int = 0
    sender_label: str = ""
    notice: str = ""
    buffer: List[Dict[str, Any]] = field(default_factory=list)


def parse_whitelist(raw: Any) -> Set[str]:
    if raw is None:
        return set()
    if isinstance(raw, (list, tuple, set)):
        parts = [str(item) for item in raw]
    else:
        parts = re.split(r"[,\s]+", str(raw))
    out: Set[str] = set()
    for part in parts:
        text = str(part or "").strip()
        if not text:
            continue
        try:
            out.add(str(int(text)))
        except (TypeError, ValueError):
            continue
    return out


def is_group_chat(chat: Dict[str, Any] | None) -> bool:
    chat = chat or {}
    return str(chat.get("type") or "") in GROUP_TYPES


def mention_hit(text: str, bot_username: str) -> bool:
    name = str(bot_username or "").lstrip("@").strip().lower()
    if not name:
        return False
    return any(token.lower() == name for token in _MENTION_RE.findall(str(text or "")))


def reply_to_bot(message: Dict[str, Any] | None, bot_id: int = 0) -> bool:
    reply = (message or {}).get("reply_to_message")
    if not isinstance(reply, dict):
        return False
    sender = reply.get("from") or {}
    if sender.get("is_bot"):
        return True
    try:
        return bool(bot_id) and int(sender.get("id") or 0) == int(bot_id)
    except (TypeError, ValueError):
        return False


def parse_names_command(text: str) -> Dict[str, str]:
    raw = str(text or "").strip()
    if not raw.lower().startswith("/names"):
        return {}
    parts = raw.split()
    if not parts or parts[0].split("@", 1)[0].lower() != "/names":
        return {}
    if len(parts) == 1:
        return {"action": "show"}
    rest = parts[1:]
    if rest[0].lower() == "add":
        alias = " ".join(rest[1:]).strip()
        return {"action": "add", "alias": alias} if alias else {"action": "show"}
    alias = " ".join(rest).strip()
    if alias.lower() in {"list", "show"}:
        return {"action": "show"}
    return {"action": "add", "alias": alias}


def extra_aliases(state: Dict[str, Any]) -> List[str]:
    items = state.get("aliases") if isinstance(state.get("aliases"), list) else []
    out: List[str] = []
    for item in items:
        text = str(item or "").strip()
        if text and text not in out:
            out.append(text)
    return out


def add_alias(state: Dict[str, Any], alias: str) -> str:
    text = str(alias or "").strip()
    if not text:
        return ""
    names = extra_aliases(state)
    if text not in names:
        names.append(text)
    state["aliases"] = names
    return text


def remember_heard(state: Dict[str, Any], token: str, *, now: float, telegram_id: int = 0, source: str = "") -> None:
    token = str(token or "").strip()
    if not token:
        return
    state["last_heard"] = {
        "token": token,
        "ts": float(now),
        "telegram_id": int(telegram_id or 0),
        "source": str(source or ""),
    }


def names_report(state: Dict[str, Any], aliases: Sequence[str] | None = None) -> str:
    names = list(aliases or DEFAULT_ALIASES)
    for extra in extra_aliases(state):
        if extra not in names:
            names.append(extra)
    lines = ["Имена, на которые я откликаюсь:"]
    lines.append(", ".join(names))
    heard = state.get("last_heard") if isinstance(state.get("last_heard"), dict) else {}
    token = str(heard.get("token") or "").strip()
    if token:
        when = heard.get("ts")
        stamp = ""
        try:
            stamp = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(float(when)))
        except (TypeError, ValueError, OSError):
            stamp = ""
        extra = f", {stamp}" if stamp else ""
        kind = "голос" if str(heard.get("source") or "") == "voice" else "текст"
        lines.append(f"Последнее обращение: «{token}» ({kind}{extra})")
    else:
        lines.append("Последнее обращение: ещё не слышал.")
    lines.append("Добавить имя: /names add <имя>")
    return "\n".join(lines)


def parse_group_allow_command(text: str) -> str:
    raw = str(text or "").strip()
    low = raw.lower()
    if not (
        low.startswith("/group")
        or low.startswith("разреши группу")
        or low.startswith("allow group")
    ):
        return ""
    match = _GROUP_ID_RE.search(raw)
    if not match:
        return ""
    try:
        return str(int(match.group(0)))
    except (TypeError, ValueError):
        return ""


def load_state(path: str | Path | None) -> Dict[str, Any]:
    if path is None:
        return {"rooms": {}, "groups": {}, "next_room": FIRST_ROOM_ID}
    file_path = Path(path)
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"rooms": {}, "groups": {}, "next_room": FIRST_ROOM_ID}
    if not isinstance(data, dict):
        return {"rooms": {}, "groups": {}, "next_room": FIRST_ROOM_ID}
    data.setdefault("rooms", {})
    data.setdefault("groups", {})
    data.setdefault("next_room", FIRST_ROOM_ID)
    return data


def save_state(path: str | Path, state: Dict[str, Any]) -> None:
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = file_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(file_path)


def remember_bot(state: Dict[str, Any], payload: Dict[str, Any] | None) -> None:
    result = (payload or {}).get("result") if isinstance(payload, dict) else None
    if not isinstance(result, dict):
        result = payload if isinstance(payload, dict) else {}
    bot_id = int(result.get("id") or 0)
    username = str(result.get("username") or "").strip()
    if bot_id or username:
        state["bot"] = {"id": bot_id, "username": username}


def allocate_room(state: Dict[str, Any], telegram_id: int, reserved: Sequence[int] = ()) -> int:
    rooms = state.setdefault("rooms", {})
    key = str(int(telegram_id))
    if key in rooms:
        return int(rooms[key])
    used = {int(value) for value in rooms.values()} | {int(item) for item in reserved if item}
    used.add(1)
    nxt = int(state.get("next_room") or FIRST_ROOM_ID)
    if nxt < FIRST_ROOM_ID:
        nxt = FIRST_ROOM_ID
    while nxt in used:
        nxt += 1
    rooms[key] = nxt
    state["next_room"] = nxt + 1
    return nxt


def _group_bucket(state: Dict[str, Any], telegram_id: int) -> Dict[str, Any]:
    groups = state.setdefault("groups", {})
    key = str(int(telegram_id))
    bucket = groups.get(key)
    if not isinstance(bucket, dict):
        bucket = {}
        groups[key] = bucket
    return bucket


def _hour_key(now: float) -> str:
    return time.strftime("%Y-%m-%dT%H", time.gmtime(now))


def _day_key(now: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(now))


def mark_replied(state: Dict[str, Any], telegram_id: int, now: float) -> None:
    _group_bucket(state, telegram_id)["last_reply_ts"] = float(now)


def add_spend(state: Dict[str, Any], telegram_id: int, amount: float, now: float) -> float:
    bucket = _group_bucket(state, telegram_id)
    day = _day_key(now)
    if bucket.get("day") != day:
        bucket["day"] = day
        bucket["spend"] = 0.0
        bucket["budget_notice"] = False
    bucket["spend"] = round(float(bucket.get("spend") or 0) + float(amount or 0), 4)
    return float(bucket["spend"])


def sender_label(sender: Dict[str, Any], fallback_id: int = 0) -> str:
    name = str(sender.get("username") or "").strip()
    if name:
        return "@" + name.lstrip("@")
    joined = " ".join(
        str(part).strip()
        for part in (sender.get("first_name"), sender.get("last_name"))
        if part
    ).strip()
    return joined or f"id:{sender.get('id') or fallback_id}"


def compose_prompt(
    text: str,
    *,
    privilege: str,
    sender: str,
    buffer: Sequence[Dict[str, Any]] | None = None,
) -> str:
    lines = [
        f"[Telegram group; from: {sender}; privilege: {privilege}]",
    ]
    recent = list(buffer or [])
    if recent:
        lines.append("Recent unaddressed messages:")
        for item in recent[-DEFAULT_BUFFER:]:
            who = str(item.get("user") or "someone")
            body = str(item.get("text") or "").strip().replace("\n", " ")
            if len(body) > 240:
                body = body[:240].rstrip() + "…"
            lines.append(f"- {who}: {body}")
    lines.append("")
    lines.append("They asked:")
    lines.append(str(text or "").strip())
    lines.append("")
    lines.append(OWNER_RULES_RU if privilege == "owner" else GUEST_RULES_RU)
    return "\n".join(lines)


def decide_group_update(
    message: Dict[str, Any],
    settings: Dict[str, Any],
    state: Dict[str, Any],
    *,
    now: float | None = None,
    aliases: Sequence[str] | None = None,
    bot_username: str = "",
    bot_id: int = 0,
    owner_id: int = 0,
    text: str | None = None,
) -> GroupDecision:
    """Decide whether a group message should be injected. Mutates ``state``."""
    now = time.time() if now is None else float(now)
    chat = message.get("chat") or {}
    sender = message.get("from") or {}
    if not is_group_chat(chat):
        return GroupDecision(action="ignore", reason="not_group")
    if sender.get("is_bot"):
        return GroupDecision(action="ignore", reason="bot")
    try:
        telegram_id = int(chat.get("id") or 0)
        user_id = int(sender.get("id") or 0)
    except (TypeError, ValueError):
        return GroupDecision(action="ignore", reason="bad_id")
    if telegram_id >= 0 or user_id <= 0:
        return GroupDecision(action="ignore", reason="bad_id")

    body = str(text if text is not None else (message.get("text") or message.get("caption") or "")).strip()
    label = sender_label(sender, user_id)
    try:
        message_id = int(message.get("message_id") or 0)
    except (TypeError, ValueError):
        message_id = 0
    is_owner = bool(owner_id) and user_id == int(owner_id)
    privilege = "owner" if is_owner else "guest"
    whitelist = parse_whitelist(settings.get("TELEGRAM_GROUP_IDS"))
    buffer_max = int(settings.get("TELEGRAM_GROUP_BUFFER") or DEFAULT_BUFFER)
    max_per_hour = int(settings.get("TELEGRAM_GROUP_MAX_PER_HOUR") or DEFAULT_MAX_PER_HOUR)
    daily_budget = float(settings.get("TELEGRAM_GROUP_DAILY_BUDGET") or DEFAULT_DAILY_BUDGET)
    names = list(aliases or load_aliases()) or list(DEFAULT_ALIASES)
    for extra in extra_aliases(state):
        if extra not in names:
            names.append(extra)
    cached_bot = state.get("bot") if isinstance(state.get("bot"), dict) else {}
    bot_username = bot_username or str(cached_bot.get("username") or "")
    bot_id = bot_id or int(cached_bot.get("id") or 0)

    if str(telegram_id) not in whitelist:
        if is_owner:
            bucket = _group_bucket(state, telegram_id)
            if bucket.get("hinted"):
                return GroupDecision(action="ignore", reason="not_whitelisted")
            bucket["hinted"] = True
            title = str(chat.get("title") or telegram_id)
            return GroupDecision(
                action="owner_hint",
                reason="not_whitelisted",
                telegram_id=telegram_id,
                user_id=user_id,
                sender_label=label,
                notice=(
                    f"Вижу группу «{title}», id {telegram_id}. "
                    f"В личке: /group {telegram_id}"
                ),
            )
        return GroupDecision(action="ignore", reason="not_whitelisted")

    reserved = []
    try:
        reserved.append(int(settings.get("TELEGRAM_CHAT_ID") or 0))
    except (TypeError, ValueError):
        pass
    room_id = allocate_room(state, telegram_id, reserved)
    bucket = _group_bucket(state, telegram_id)

    addressed = False
    address_reason = ""
    name_token = addressing_hit(body, names)
    if mention_hit(body, bot_username):
        addressed, address_reason = True, "mention"
    elif reply_to_bot(message, bot_id):
        addressed, address_reason = True, "reply"
    elif name_token:
        addressed, address_reason = True, "name"
        heard_source = "voice" if (message.get("voice") or message.get("audio")) else "text"
        remember_heard(state, name_token, now=now, telegram_id=telegram_id, source=heard_source)
    if not body:
        return GroupDecision(action="ignore", reason="empty", telegram_id=telegram_id, user_id=user_id)

    if body.startswith("/") and not is_owner:
        return GroupDecision(action="ignore", reason="guest_slash", telegram_id=telegram_id, user_id=user_id)
    if body.startswith("/") and is_owner:
        addressed = True
        address_reason = address_reason or "owner_command"

    if not addressed:
        buf = list(bucket.get("buffer") or [])
        buf.append({"ts": now, "user": label, "text": body, "message_id": message_id})
        bucket["buffer"] = buf[-max(1, buffer_max):]
        return GroupDecision(action="buffer", reason="unaddressed", telegram_id=telegram_id, user_id=user_id)

    hour = _hour_key(now)
    if bucket.get("hour_key") != hour:
        bucket["hour_key"] = hour
        bucket["hour_count"] = 0
    if int(bucket.get("hour_count") or 0) >= max_per_hour:
        return GroupDecision(action="limited", reason="hourly", telegram_id=telegram_id, user_id=user_id)

    day = _day_key(now)
    if bucket.get("day") != day:
        bucket["day"] = day
        bucket["spend"] = 0.0
        bucket["budget_notice"] = False
    if float(bucket.get("spend") or 0) >= daily_budget:
        notice = ""
        if not bucket.get("budget_notice"):
            bucket["budget_notice"] = True
            notice = "На сегодня лимит группы исчерпан."
        return GroupDecision(
            action="limited",
            reason="budget",
            telegram_id=telegram_id,
            user_id=user_id,
            notice=notice,
        )

    recent = list(bucket.get("buffer") or [])
    bucket["buffer"] = []
    bucket["hour_count"] = int(bucket.get("hour_count") or 0) + 1
    prompt = compose_prompt(body, privilege=privilege, sender=label, buffer=recent)
    return GroupDecision(
        action="inject",
        reason=address_reason,
        privilege=privilege,
        room_id=room_id,
        telegram_id=telegram_id,
        user_id=user_id,
        text=body,
        prompt=prompt,
        reply_to_message_id=message_id,
        sender_label=label,
        buffer=recent,
    )
