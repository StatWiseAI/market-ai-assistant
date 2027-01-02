"""Live quotes straight from TradingView's public scanner API (keyless, real-time).
Used for the headline price so the app shows the true live market, not the delayed
Yahoo analytics feed. Falls back to None on any failure — callers keep working."""
import json
import urllib.request

ENDPOINT = "https://scanner.tradingview.com/global/scan"
_UA = {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}


def get_tv_quote(tv_symbol: str) -> dict | None:
    """Return {'close': float, 'chg_pct': float} for one TV symbol, e.g. 'OANDA:XAUUSD'."""
    if not tv_symbol:
        return None
    body = {"symbols": {"tickers": [tv_symbol], "query": {"types": []}},
            "columns": ["name", "close", "change"]}
    try:
        req = urllib.request.Request(ENDPOINT, data=json.dumps(body).encode(),
                                     headers=_UA)
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read().decode())
        row = data["data"][0]["d"]
        return {"close": float(row[1]), "chg_pct": float(row[2])}
    except Exception:  # noqa: BLE001 — any failure -> graceful fallback to Yahoo
        return None
