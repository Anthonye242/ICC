"""Send alerts to Telegram or Discord, and remember which ones were already sent."""
from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

STATE = Path("data/alert_state.json")


def channels() -> list[str]:
    out = []
    if os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"):
        out.append("telegram")
    if os.environ.get("DISCORD_WEBHOOK_URL"):
        out.append("discord")
    return out


def send(text: str) -> list[str]:
    """Deliver `text` to every configured channel. Returns the channels that accepted it;
    a channel that fails is reported on stderr and left out, it does not stop the others."""
    sent = []
    for name in channels():
        try:
            if name == "telegram":
                url = f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage"
                body = urllib.parse.urlencode({"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text}).encode()
                req = urllib.request.Request(url, data=body)
            else:
                req = urllib.request.Request(
                    os.environ["DISCORD_WEBHOOK_URL"],
                    data=json.dumps({"content": text}).encode(),
                    headers={"Content-Type": "application/json", "User-Agent": "icc-agent"},
                )
            urllib.request.urlopen(req, timeout=20).read()
            sent.append(name)
        except Exception as e:  # the alert stays unsent and is tried again on the next run
            print(f"{name}: could not send ({type(e).__name__})", file=sys.stderr)
    return sent


def event_key(e: dict) -> str:
    key = f"{e['symbol']}|{e['type']}|{e['time'].isoformat()}"
    return f"{key}|{e['read']}" if e.get("read") else key  # a second read alerts separately


def _seen() -> set[str]:
    return set(json.loads(STATE.read_text())) if STATE.exists() else set()


def unseen(events: list[dict]) -> list[dict]:
    """Events not alerted before. Call mark_sent once a channel has accepted one."""
    seen = _seen()
    return [e for e in events if event_key(e) not in seen]


def mark_sent(events: list[dict]) -> None:
    """Remember these events as alerted, so they are not sent again."""
    if not events:
        return
    STATE.parent.mkdir(parents=True, exist_ok=True)
    keep = sorted(_seen() | {event_key(e) for e in events})[-5000:]
    STATE.write_text(json.dumps(keep))
