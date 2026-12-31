import time

from deploy.server.patch_group_voice import HELPERS, patch


def message(mid, chat=-1, thread=1):
    return dict(chat={"id": chat}, message_thread_id=thread, message_id=mid, date=int(time.time()))


def test_voice_batch():
    ctx = {}
    exec(HELPERS, ctx)
    remember, attach = ctx["_remember_voice"], ctx["_with_voices"]
    for i in range(1, 13):
        remember(message(i), f"note-{i}." if i != 4 else "")
    remember(message(2), "note-2.")
    remember(message(3, -2), "foreign")
    remember(message(5, thread=7), "foreign")
    remember(dict(message(0), date=1), "expired")
    msg = message(13)
    text = attach(msg, "Юрмунг, сделай саммари голосовых")
    assert text.count("note-") == 11 and "не удалось" in text
    assert "foreign" not in text and "expired" not in text
    assert text.index("note-1.") < text.index("note-12.")
    assert attach(msg, "Юрмунг, привет") == "Юрмунг, привет"
    msg["reply_to_message"] = dict(message(2), voice={"duration": 12})
    assert attach(msg, "Юрмунг, что тут?").count("note-") == 1
    assert ctx["_explicitly_named"]("Йормунг, привет")
    assert not ctx["_explicitly_named"]("обычный разговор")


def test_patch_idempotent():
    source = '''def _make_poller(api):
    async def poller() -> None:
        while True:
            try:
                updates = await client.get_updates(offset)
                for update in updates[:max_updates]:
                    pass
            except Exception:
                pass
            if voice:
                if file_id:
                    if client:
                        if api:
                            await client.send_chat_action(chat_id, "record_voice")
                            try:
                                api.log("info", "Transcribing audio via local Whisper backend...")
                            except Exception:
                                pass
                    # Translate commands to safe natural-language text.
                    document_meta = message.get("document") or {}
'''
    result = patch(source)
    assert patch(result) == result
    assert result.index("_remember_voice(message, text)") < result.index("_with_voices(message, safe_text)")


def test_wait_then_collect_only_sender_and_topic(monkeypatch):
    ctx = {}
    exec(HELPERS, ctx)
    clock = [0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    pending = {}
    request = "Юрмунг, сделай саммари и поручения по голосовым"
    msg = dict(message(10), text=request, **{"from": {"id": 42}})
    update = dict(message=msg, update_id=90)
    assert ctx["_arm_voice"](pending, update, request) == 60
    due = lambda: list(ctx["_with_due"]([], pending, 20))
    clock[0] = 50
    assert not due()
    for mid, instant in [(11, 51), (13, 64)]:
        clock[0] = instant
        note = dict(msg, message_id=mid)
        assert ctx["_collect_voice"](pending, note)
        ctx["_remember_voice"](note, f"note-{mid}")
    for other in [dict(msg, message_thread_id=2), dict(msg, chat={"id": -2}),
                  dict(msg, **{"from": {"id": 43}})]:
        assert not ctx["_collect_voice"](pending, dict(other, message_id=12))
    ctx["_remember_voice"](message(12), "foreign")
    clock[0] = 78
    assert not due()
    clock[0] = 79
    result, = due()
    assert result["update_id"] == 90 and not due()
    text = ctx["_with_voices"](msg, request, result["_voice_ids"])
    assert text.index("note-11") < text.index("note-13") and "foreign" not in text


def test_prior_fallback_and_reply():
    ctx = {}
    exec(HELPERS, ctx)
    pending = {}
    request = "Юрмунг, саммари голосовых"
    msg = dict(message(10), text=request, **{"from": {"id": 42}})
    ctx["_remember_voice"](message(1), "prior")
    assert ctx["_arm_voice"](pending, dict(message=msg), request) == 15
    assert "prior" in ctx["_with_voices"](msg, request, set())
    msg["reply_to_message"] = dict(message(1), voice={})
    assert not ctx["_arm_voice"]({}, dict(message=msg), request)


def test_voice_retry_and_error_messages():
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    import httpx

    sleep = AsyncMock()
    api = Mock()
    stt = AsyncMock(return_value="заведи задачу")
    ctx = dict(asyncio=SimpleNamespace(sleep=sleep), _transcribe_voice=stt)
    exec(HELPERS, ctx)
    client = AsyncMock()
    client.send_chat_action.side_effect = httpx.ConnectError("offline")

    def read(*responses):
        client.download_file.side_effect = responses
        return asyncio.run(ctx["_read_voice"](api, client, "test", 1, "ru"))

    failure = httpx.ConnectError("offline")
    assert read(failure, httpx.ReadTimeout("timeout"), b"audio")[0] == "заведи задачу"
    assert sleep.await_count == 2
    stt.assert_awaited_once_with(api, b"audio")
    assert "скачать" in read(failure, failure, failure)[1]
    assert "скачать" in read(RuntimeError("missing"))[1]
    assert "скачать" in read(b"")[1]
    assert sleep.await_count == 4 and stt.await_count == 1
    stt.return_value = ""
    assert read(b"quiet")[1] == "Речь не распознана."
    stt.side_effect = RuntimeError("unavailable")
    assert "Ошибка распознавания" in read(b"audio")[1]
