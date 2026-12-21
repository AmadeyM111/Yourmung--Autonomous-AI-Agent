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
    async def poll():
        for message in updates:
            if voice:
                if file_id:
                    if client:
                        if api:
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
