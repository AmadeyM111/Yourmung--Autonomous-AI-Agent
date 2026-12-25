# Server deployment

The server runs the stack with `COMPOSE_FILE=docker-compose.yml:docker-compose.server.yml` (set in the untracked `.env`).
`docker-compose.server.yml` carries the SOCKS proxy for Telegram, the pinned network subnet and the patched-file mounts.

Auto-deploy from the `deploy` branch: `yourmung-deploy.timer` runs `deploy.sh` every 2 minutes. It fast-forwards the checked-out branch (`deploy`) to its `origin` counterpart,
rebuilds the image only when `Dockerfile`, requirements, `pyproject.toml` or `uv.lock` change, recreates the container
only when compose files or the mounted patched files change, and otherwise does nothing. Secrets stay in `.env`.

One-time install on the server:

    cp deploy/server/tg-socks.service deploy/server/yourmung-deploy.service deploy/server/yourmung-deploy.timer /etc/systemd/system/
    systemctl daemon-reload && systemctl enable --now tg-socks yourmung-deploy.timer

Release flow: work on `main`, then promote with `git push origin main:deploy` (fast-forward only). The server never follows `main` directly.

### Group voice on the split Telegram bridge

For the version with `telegram_plugin_support.py` and `_transcribe_voice`, run
`python3 deploy/server/patch_group_voice.py "$DATA/skills/ouroboroshub/telegram-bridge/plugin.py"`
after installation or replacement of the bridge and before its normal startup
review. Use the installed source, never the runtime import cache. The newer
parked-file bridge uses a different layout and is intentionally rejected.

Set the Deepgram API key in private settings and include
`-f docker-compose.deepgram.yml` last in the Compose command to opt into
Deepgram for voice and audio files. Recreate the service to apply the environment.
Verify review status and Telegram polling after restart.

Unaddressed group voice notes are context only. Name the bot and request a
summary or reply to a particular voice note. Context is scoped to chat and topic.
Up to 256 recent notes stay in process memory, expire from retrieval after six
hours and disappear on restart. Each request includes up to 32 notes and 48,000
transcript characters. Timestamps are Moscow time. No historical Telegram fetch.

V2 also accepts an addressed group text such as “Юрмунг, сделай саммари
по голосовым” before forwarding voice notes. The bot acknowledges the wait.
It allows 60 seconds for the first note (15 if the topic has recent notes),
then resets a 15-second quiet period after each transcription. New notes
from the requester in that topic take precedence over the earlier context.
Without new notes the existing context is used. Replies remain immediate.
A new request by the same sender in that topic replaces the pending one.
Restarting the poller clears pending requests. Reapply the same script to
upgrade V1 in place.
