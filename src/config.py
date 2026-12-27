"""
config.py
---------
Central configuration for the MarketPulse AI Agent.

SYMBOLS maps the human-readable name shown in the dashboard to the
real ticker symbol used by Yahoo Finance (via the `yfinance` library).
TV_SYMBOLS maps the same names to TradingView widget symbols, so the
embedded TradingView chart shows the same instrument live.
"""

SYMBOLS = {
    "BTC/USDT": "BTC-USD",
    "ETH/USDT": "ETH-USD",
    "Apple": "AAPL",
    "Tesla": "TSLA",
    "Nvidia": "NVDA",
    "EUR/USD": "EURUSD=X",
    "GBP/USD": "GBPUSD=X",
    "Gold": "GC=F",
    "Crude Oil": "CL=F",
}

# TradingView widget symbols for the embedded live chart (same keys as SYMBOLS).
TV_SYMBOLS = {
    "BTC/USDT": "BINANCE:BTCUSDT",
    "ETH/USDT": "BINANCE:ETHUSDT",
    "Apple": "NASDAQ:AAPL",
    "Tesla": "NASDAQ:TSLA",
    "Nvidia": "NASDAQ:NVDA",
    "EUR/USD": "FX:EURUSD",
    "GBP/USD": "FX:GBPUSD",
    "Gold": "OANDA:XAUUSD",
    "Crude Oil": "TVC:USOIL",
}

# Timeframes offered in the app. Yahoo intraday limits: 1m -> last ~7 days,
# 5m/15m/30m/60m -> last ~60 days, so keep default lookbacks short.
INTERVALS = ["1m", "5m", "15m", "30m", "1h", "4h", "1d", "1wk"]
DEFAULT_INTERVAL = "5m"
DEFAULT_PERIOD = "5d"

# TradingView widget interval codes (widget API values), keyed by our intervals.
TV_INTERVALS = {"1m": "1", "5m": "5", "15m": "15", "30m": "30",
                "1h": "60", "4h": "240", "1d": "D", "1wk": "W"}

# Fallback interval/period pair when intraday data is unavailable
# (weekends, rate limits, some forex/futures tickers).
FALLBACK_INTERVAL = "1d"
FALLBACK_PERIOD = "6mo"

# Live refresh cadence (seconds) for the auto-refresh component.
REFRESH_SECONDS = 60

# Lookback windows: the user picks a WINDOW (how far back the chart reaches);
# the app picks the bar size that fits Yahoo's limits automatically
# (1m -> 7 days cap, 5m/15m/30m -> 60d, 1h -> 730d, >=1d -> full history).
# "trim" cuts the fetched window to the exact duration requested.
LOOKBACK_MAP = {
    "1 hour":   {"interval": "1m",  "period": "1d",  "trim": "1h", "tv": "1"},
    "4 hours":  {"interval": "5m",  "period": "1d",  "trim": "4h", "tv": "5"},
    "1 day":    {"interval": "5m",  "period": "1d",  "trim": None, "tv": "5"},
    "5 days":   {"interval": "15m", "period": "5d",  "trim": None, "tv": "15"},
    "1 week":   {"interval": "1h",  "period": "1mo", "trim": "7D", "tv": "60"},
    "1 month":  {"interval": "1h",  "period": "1mo", "trim": None, "tv": "60"},
    "3 months": {"interval": "1h",  "period": "3mo", "trim": None, "tv": "60"},
    "6 months": {"interval": "1h",  "period": "6mo", "trim": None, "tv": "60"},
    "1 year":   {"interval": "1d",  "period": "1y",  "trim": None, "tv": "D"},
    "2 years":  {"interval": "1d",  "period": "2y",  "trim": None, "tv": "D"},
    "5 years":  {"interval": "1wk", "period": "5y",  "trim": None, "tv": "W"},
    "Max":      {"interval": "1mo", "period": "max", "trim": None, "tv": "M"},
}
