from __future__ import annotations

from ouroboros.telegram_group import (
    allocate_room,
    compose_prompt,
    decide_group_update,
    mention_hit,
    parse_group_allow_command,
    parse_whitelist,
    reply_to_bot,
)


def _msg(text, *, chat_id=-100123, user_id=7, chat_type="supergroup", reply=None, title="team"):
    message = {
        "message_id": 11,
        "text": text,
        "chat": {"id": chat_id, "type": chat_type, "title": title},
        "from": {"id": user_id, "username": "alice", "is_bot": False},
    }
    if reply is not None:
        message["reply_to_message"] = reply
    return message


def test_parse_whitelist_and_allow_command():
    assert parse_whitelist("-1001, -1002") == {"-1001", "-1002"}
    assert parse_group_allow_command("/group -1001234567890") == "-1001234567890"
    assert parse_group_allow_command("разреши группу -1001234567890") == "-1001234567890"
    assert parse_group_allow_command("привет") == ""


def test_mention_and_reply_to_bot():
    assert mention_hit("эй @yourmung_bot сводка", "yourmung_bot")
    assert not mention_hit("эй @someone", "yourmung_bot")
    assert reply_to_bot({"reply_to_message": {"from": {"is_bot": True, "id": 1}}}, 1)
    assert not reply_to_bot({"reply_to_message": {"from": {"is_bot": False, "id": 9}}}, 1)


def test_name_address_injects_and_buffers_the_rest():
    settings = {"TELEGRAM_GROUP_IDS": "-100123", "TELEGRAM_CHAT_ID": "42"}
    state = {}
    buffered = decide_group_update(
        _msg("обсудим почту"), settings, state, now=1_000, owner_id=42
    )
    assert buffered.action == "buffer"
    hit = decide_group_update(
        _msg("Юрмунг, сводка по почте"), settings, state, now=1_010, owner_id=42
    )
    assert hit.action == "inject"
    assert hit.reason == "name"
    assert hit.privilege == "guest"
    assert hit.room_id >= 2
    assert hit.room_id != 42
    assert "обсудим почту" in hit.prompt
    assert "privilege: guest" in hit.prompt


def test_followup_window_without_name():
    settings = {
        "TELEGRAM_GROUP_IDS": "-100123",
        "TELEGRAM_GROUP_FOLLOWUP_SEC": 240,
        "TELEGRAM_CHAT_ID": "42",
    }
    state = {}
    first = decide_group_update(_msg("yourmung ping"), settings, state, now=5_000, owner_id=42)
    assert first.action == "inject"
    state["groups"]["-100123"]["last_reply_ts"] = 5_000
    follow = decide_group_update(_msg("а теперь детали"), settings, state, now=5_100, owner_id=42)
    assert follow.action == "buffer"
    assert follow.reason == "unaddressed"


def test_owner_hint_outside_whitelist_once():
    settings = {"TELEGRAM_GROUP_IDS": "", "TELEGRAM_CHAT_ID": "42"}
    state = {}
    first = decide_group_update(_msg("yourmung", user_id=42), settings, state, now=1, owner_id=42)
    assert first.action == "owner_hint"
    assert "/group -100123" in first.notice
    second = decide_group_update(_msg("yourmung", user_id=42), settings, state, now=2, owner_id=42)
    assert second.action == "ignore"


def test_guest_slash_dropped_owner_slash_injected():
    settings = {"TELEGRAM_GROUP_IDS": "-100123", "TELEGRAM_CHAT_ID": "42"}
    guest = decide_group_update(_msg("/panic", user_id=7), settings, {}, now=1, owner_id=42)
    assert guest.action == "ignore"
    owner = decide_group_update(_msg("/status", user_id=42), settings, {}, now=1, owner_id=42)
    assert owner.action == "inject"
    assert owner.privilege == "owner"


def test_hourly_and_budget_limits():
    settings = {
        "TELEGRAM_GROUP_IDS": "-100123",
        "TELEGRAM_GROUP_MAX_PER_HOUR": 1,
        "TELEGRAM_GROUP_DAILY_BUDGET": 2.0,
        "TELEGRAM_CHAT_ID": "42",
    }
    state = {}
    first = decide_group_update(_msg("yourmung one"), settings, state, now=10, owner_id=42)
    assert first.action == "inject"
    second = decide_group_update(_msg("yourmung two"), settings, state, now=20, owner_id=42)
    assert second.action == "limited"
    assert second.reason == "hourly"
    state = {"groups": {"-100123": {"day": "1970-01-01", "spend": 2.0, "hour_key": "nope", "hour_count": 0}}}
    broke = decide_group_update(_msg("yourmung pay"), settings, state, now=10, owner_id=42)
    assert broke.action == "limited"
    assert broke.reason == "budget"


def test_allocate_room_skips_owner_id():
    state = {}
    room = allocate_room(state, -100123, reserved=(2, 42))
    assert room == 3
    assert allocate_room(state, -100123, reserved=(2, 42)) == 3


def test_names_command_and_last_heard():
    from ouroboros.telegram_group import add_alias, names_report, parse_names_command

    assert parse_names_command("/names") == {"action": "show"}
    assert parse_names_command("/names add юрмик") == {"action": "add", "alias": "юрмик"}
    settings = {"TELEGRAM_GROUP_IDS": "-100123", "TELEGRAM_CHAT_ID": "42"}
    state = {}
    hit = decide_group_update(_msg("Юрмунг, сводка"), settings, state, now=1_000, owner_id=42)
    assert hit.action == "inject"
    assert state["last_heard"]["token"] == "Юрмунг"
    assert state["last_heard"]["source"] == "text"
    voice = _msg("your mung, сводка")
    voice["voice"] = {"duration": 2, "file_id": "x"}
    del voice["text"]
    voiced = decide_group_update(voice, settings, state, now=1_100, owner_id=42, text="your mung, сводка")
    assert voiced.action == "inject"
    assert state["last_heard"]["token"] == "your mung"
    assert state["last_heard"]["source"] == "voice"
    add_alias(state, "юрмик")
    report = names_report(state)
    assert "юрмик" in report
    assert "юрмунг" in report
    assert "голос" in report
    assert "your mung" in report


def test_compose_prompt_includes_rules():
    text = compose_prompt("сводка", privilege="guest", sender="@alice", buffer=[{"user": "bob", "text": "hi"}])
    assert "bob: hi" in text
    assert "GTrack" in text
    assert "@alice" in text
