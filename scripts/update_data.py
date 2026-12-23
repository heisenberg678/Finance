"""Fetch real market numbers and save them to data/market.json.

Only values that a source actually returned are saved, each with the time it was true.
If nothing can be fetched for an item, its last real value is kept with its old time.
"""
import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))
OUT = Path(__file__).resolve().parent.parent / "data" / "market.json"

# key, label, Yahoo symbol, prefix, decimals
ITEMS = [
    ("SENSEX", "SENSEX", "^BSESN", "", 0),
    ("NIFTY", "NIFTY 50", "^NSEI", "", 2),
    ("BANKNIFTY", "NIFTY BANK", "^NSEBANK", "", 2),
    ("NIFTYIT", "NIFTY IT", "^CNXIT", "", 2),
    ("USDINR", "USD / INR", "INR=X", "₹", 2),
    ("CRUDE", "BRENT CRUDE", "BZ=F", "$", 2),   # dollars per barrel
    ("BTC", "BITCOIN", "BTC-USD", "$", 0),
]
NSE_NAMES = {"NIFTY 50": "NIFTY", "NIFTY BANK": "BANKNIFTY", "NIFTY IT": "NIFTYIT"}


def get(url):
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=15) as reply:
            return json.loads(reply.read().decode())
    except Exception as error:
        print(f"  [warn] {url.split('?')[0]} -> {error}")
        return None


def entry(value, asof, source, change=None, pct=None):
    return {"value": round(float(value), 4), "asof": int(asof), "source": source,
            "change": None if change is None else round(float(change), 4),
            "pct": None if pct is None else round(float(pct), 4)}


def from_yahoo(symbol):
    data = get(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?interval=5m&range=1d")
    try:
        meta = data["chart"]["result"][0]["meta"]
        value, asof = meta["regularMarketPrice"], meta["regularMarketTime"]
    except (TypeError, KeyError, IndexError):
        return None
    before = meta.get("previousClose") or meta.get("chartPreviousClose")
    if not before:
        return entry(value, asof, "Yahoo Finance")
    return entry(value, asof, "Yahoo Finance", value - before, (value - before) / before * 100)


def from_nse(wanted):
    data = get("https://www.nseindia.com/api/allIndices") or {}
    try:
        asof = datetime.strptime(data["timestamp"], "%d-%b-%Y %H:%M").replace(tzinfo=IST).timestamp()
    except (KeyError, ValueError):
        return {}
    found = {}
    for row in data.get("data", []):
        key = NSE_NAMES.get(row.get("index") or row.get("indexSymbol"))
        if key in wanted and row.get("last"):
            found[key] = entry(row["last"], asof, "NSE", row.get("variation"), row.get("percentChange"))
    return found


def from_coingecko():
    data = get("https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd"
               "&include_24hr_change=true&include_last_updated_at=true")
    try:
        coin = data["bitcoin"]
        value, asof = coin["usd"], coin["last_updated_at"]
    except (TypeError, KeyError):
        return None
    pct = coin.get("usd_24h_change")
    change = None if pct is None else value - value / (1 + pct / 100)
    return entry(value, asof, "CoinGecko", change, pct)


def from_er_api():
    data = get("https://open.er-api.com/v6/latest/USD")
    try:
        return entry(data["rates"]["INR"], data["time_last_update_unix"], "ExchangeRate-API")
    except (TypeError, KeyError):
        return None


def main():
    try:
        old = json.loads(OUT.read_text(encoding="utf-8")).get("items", {})
    except (OSError, ValueError):
        old = {}

    found = {}
    for key, _, symbol, _, _ in ITEMS:
        result = from_yahoo(symbol)
        if result:
            found[key] = result
        time.sleep(1)

    missing = {key for key in NSE_NAMES.values() if key not in found}
    if missing:
        found.update(from_nse(missing))
    for key, fallback in (("BTC", from_coingecko), ("USDINR", from_er_api)):
        if key not in found:
            result = fallback()
            if result:
                found[key] = result

    items = {}
    for key, label, _, prefix, decimals in ITEMS:
        value = found.get(key)
        previous = old.get(key)
        if previous and (not value or value["asof"] < previous["asof"]):
            value = previous
        if value:
            items[key] = dict(value, label=label, prefix=prefix, decimals=decimals)
            print(f"  {label}: {items[key]['value']:,.2f}  (as of "
                  f"{datetime.fromtimestamp(items[key]['asof'], IST):%d %b %H:%M IST}, {items[key]['source']})")
        else:
            print(f"  {label}: no real value available")

    if items == old:
        print("Nothing changed.")
        return
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"updated": datetime.now(IST).isoformat(timespec="seconds"), "items": items},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Saved {len(items)} values.")


if __name__ == "__main__":
    main()
