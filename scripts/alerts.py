"""Sends the two daily news alerts through OneSignal.

Run every 10 minutes by the price job. It sends the morning alert once between
8:30 and 11:00 and the evening one once between 4:00 and 6:30 (India time).
ALERT_TEST=true sends a test alert straight away.
"""
import json
import os
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

APP_ID = "8116dc75-7394-4bf6-bcaf-74200e416413"  # public by design
SITE = "https://heisenberg678.github.io/Finance/"  # change if the site moves
IST = timezone(timedelta(hours=5, minutes=30))
DATA = Path(__file__).resolve().parent.parent / "data"
SLOTS = {"morning": (8 * 60 + 30, 11 * 60), "evening": (16 * 60, 18 * 60 + 30)}


def read(name, fallback):
    try:
        return json.loads((DATA / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback


def slot_for(now):
    minutes = now.hour * 60 + now.minute
    return next((s for s, (a, b) in SLOTS.items() if a <= minutes < b), None)


def top_headlines(now, count):
    """The most important stories from official feeds in the last 18 hours."""
    since = now.timestamp() - 18 * 3600
    recent = [s for s in read("feeds.json", []) if (s.get("time") or 0) >= since]
    recent.sort(key=lambda s: (s.get("weight") or 0, s.get("time") or 0), reverse=True)
    return [s["headline"].strip() for s in recent[:count]]


def market_line(now):
    """Today's Sensex and Nifty, or nothing on a day the market did not trade."""
    items = read("market.json", {}).get("items", {})
    parts = []
    for key, name in (("SENSEX", "Sensex"), ("NIFTY", "Nifty")):
        item = items.get(key) or {}
        if item.get("pct") is None or not item.get("asof"):
            continue
        if datetime.fromtimestamp(item["asof"], IST).date() == now.date():
            parts.append(f"{name} {item['value']:,.0f} ({item['pct']:+.2f}%)")
    return " | ".join(parts)


def message(slot, now):
    if slot == "morning":
        lines = top_headlines(now, 2)
        return ("Today's top news", "\n".join(lines)) if lines else None
    market = market_line(now)
    lines = top_headlines(now, 1 if market else 2)
    if market:
        return "Market wrap", "\n".join([market] + lines)
    return ("Evening news", "\n".join(lines)) if lines else None


def send(key, title, body, once_id):
    payload = {
        "app_id": APP_ID, "target_channel": "push", "included_segments": ["Total Subscriptions"],
        "headings": {"en": title}, "contents": {"en": body[:300]}, "url": SITE,
        "chrome_web_icon": SITE + "icons/icon-192.png",
        "idempotency_key": once_id,  # the same alert can never go out twice
        "ttl": 6 * 3600,
    }
    request = urllib.request.Request(
        "https://api.onesignal.com/notifications", data=json.dumps(payload).encode(),
        headers={"Authorization": f"Key {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as error:
        raise SystemExit(f"OneSignal refused the alert: {error.code} {error.read().decode()[:300]}")


def main():
    now = datetime.now(IST)
    test = os.environ.get("ALERT_TEST") == "true"
    key = os.environ.get("ONESIGNAL_API_KEY", "").strip()
    if not key:
        print("No ONESIGNAL_API_KEY secret, so no alert was sent.")
        if test:
            raise SystemExit(1)
        return
    sent = read("alerts.json", {})
    today = now.date().isoformat()
    slot = slot_for(now)
    if test:
        title, body = "NEWSPACE test alert", "Alerts are working."
        once_id = str(uuid.uuid4())
    else:
        if not slot or sent.get(slot) == today:
            print("No alert due now.")
            return
        text = message(slot, now)
        if not text:
            print("No fresh news to send yet.")
            return
        title, body = text
        once_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{SITE}{today}/{slot}"))
    reply = send(key, title, body, once_id)
    print("OneSignal answered:", json.dumps(reply)[:300])
    if not test:
        sent[slot] = today
        (DATA / "alerts.json").write_text(json.dumps(sent) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
