"""Send alerts to Telegram or Discord, and remember which ones were already sent."""
from __future__ import annotations

import json
import os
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
    """Deliver `text` to every configured channel. Returns the channels that accepted it."""
    sent = []
    if "telegram" in channels():
        url = f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage"
        body = urllib.parse.urlencode({"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text}).encode()
        urllib.request.urlopen(urllib.request.Request(url, data=body), timeout=20).read()
        sent.append("telegram")
    if "discord" in channels():
        req = urllib.request.Request(
            os.environ["DISCORD_WEBHOOK_URL"],
            data=json.dumps({"content": text}).encode(),
            headers={"Content-Type": "application/json", "User-Agent": "icc-agent"},
        )
        urllib.request.urlopen(req, timeout=20).read()
        sent.append("discord")
    return sent


def event_key(e: dict) -> str:
    key = f"{e['symbol']}|{e['type']}|{e['time'].isoformat()}"
    return f"{key}|{e['read']}" if e.get("read") else key  # a second read alerts separately


def unseen(events: list[dict]) -> list[dict]:
    """Events not alerted before. Marks them as seen."""
    seen = set(json.loads(STATE.read_text())) if STATE.exists() else set()
    fresh = [e for e in events if event_key(e) not in seen]
    if fresh:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        keep = sorted(seen | {event_key(e) for e in fresh})[-5000:]
        STATE.write_text(json.dumps(keep))
    return fresh
