# ============================================================
# advanced_analysis.py — Volume Profile, Fibonacci, AMD phases
# ------------------------------------------------------------
# Pure pandas/numpy implementations for the MarketPulse app.
# All of these are DESCRIPTIVE/heuristic tools, not predictions:
#   - Volume Profile: traded volume per price bin (POC + value area)
#   - Fibonacci:      auto swing high/low retracement levels
#   - AMD phases:     ICT-inspired accumulation / manipulation /
#                     distribution heuristic on the visible window
# ============================================================
from __future__ import annotations

import numpy as np
import pandas as pd


# ---------------------------------------------------------------- volume profile
def volume_profile(df: pd.DataFrame, bins: int = 24) -> dict:
    """Distribute each bar's volume across its OHLC range, then bin by price."""
    px = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
    lo, hi = float(px["Low"].min()), float(px["High"].max())
    if hi <= lo:
        lo, hi = lo - 1e-9, hi + 1e-9
    edges = np.linspace(lo, hi, bins + 1)
    centers = (edges[:-1] + edges[1:]) / 2
    vol = np.zeros(bins)

    span = (px["High"] - px["Low"]).clip(lower=1e-9)
    # fraction of the bar's volume assigned to each bin = overlap of bar range with bin
    for i in range(bins):
        overlap = (np.minimum(px["High"], edges[i + 1]) - np.maximum(px["Low"], edges[i])).clip(lower=0)
        vol[i] = float((overlap / span * px["Volume"]).sum())

    prof = pd.DataFrame({"price": centers, "volume": vol})
    poc_idx = int(prof["volume"].idxmax()) if prof["volume"].sum() > 0 else None
    poc = float(prof.loc[poc_idx, "price"]) if poc_idx is not None else np.nan
    total = prof["volume"].sum()
    # 70% value area around POC
    va = prof.sort_values("volume", ascending=False)
    va_cum = va["volume"].cumsum() / total if total else va["volume"].cumsum()
    in_va = va[va_cum <= 0.70]["price"]
    value_area = (float(in_va.min()), float(in_va.max())) if len(in_va) else (np.nan, np.nan)
    return {"profile": prof, "poc": poc, "value_area": value_area}


# ---------------------------------------------------------------- fibonacci
def fib_levels(df: pd.DataFrame, lookback: int = 120) -> dict:
    """Auto retracement levels from the visible swing high/low."""
    w = df.tail(lookback)
    hi_i, lo_i = w["High"].idxmax(), w["Low"].idxmin()
    hi, lo = float(w["High"].max()), float(w["Low"].min())
    if hi <= lo:
        return {"levels": {}, "direction": "range"}
    direction = "up (retracements below)" if hi_i > lo_i else "down (retracements above)"
    ratios = [0.236, 0.382, 0.5, 0.618, 0.786]
    levels = {f"{r:.3f}": hi - (hi - lo) * r for r in ratios}
    return {"levels": levels, "direction": direction, "swing_high": hi,
            "swing_low": lo, "high_time": str(hi_i), "low_time": str(lo_i)}


# ---------------------------------------------------------------- AMD heuristic
def amd_phases(df: pd.DataFrame, n_segments: int = 6) -> dict:
    """
    ICT-inspired Accumulation/Manipulation/Distribution heuristic over the
    visible window. Splits the window into segments and labels each by
    range compression (accumulation), a sharp raid through a prior extreme
    (manipulation) or a volume-backed expansion move (distribution).
    This is a teaching heuristic — NOT a prediction of smart-money behaviour.
    """
    seg_len = max(len(df) // n_segments, 5)
    rows = []
    prev_high = prev_low = np.nan
    for i in range(0, len(df) - seg_len + 1, seg_len):
        seg = df.iloc[i:i + seg_len]
        rng = float(seg["High"].max() - seg["Low"].min())
        price_range = float(df["Close"].max() - df["Close"].min()) or 1e-9
        rel_range = rng / price_range
        ret = float(seg["Close"].iloc[-1] / seg["Close"].iloc[0] - 1)
        vol_z = float((seg["Volume"].mean() - df["Volume"].mean()) /
                      (df["Volume"].std() + 1e-9))
        raid = (prev_high == prev_high and seg["High"].max() > prev_high * 1.0005 and ret < 0) or \
               (prev_low == prev_low and seg["Low"].min() < prev_low * 0.9995 and ret > 0)
        if raid:
            phase = "Manipulation (liquidity raid)"
        elif vol_z > 0.5 and abs(ret) > 2 * rel_range and abs(ret) > 0.002:
            phase = f"Distribution (expansion, {'up' if ret > 0 else 'down'})"
        elif rel_range < 0.25 and vol_z < 0.3:
            phase = "Accumulation (range, low vol)"
        else:
            phase = "Neutral / trending"
        rows.append({"from": str(seg.index[0]), "to": str(seg.index[-1]),
                     "return_%": round(ret * 100, 2), "rel_range": round(rel_range, 2),
                     "volume_z": round(vol_z, 2), "phase": phase})
        prev_high, prev_low = float(seg["High"].max()), float(seg["Low"].min())
    return {"segments": pd.DataFrame(rows),
            "note": "ICT-inspired heuristic on the visible window — descriptive only, "
                    "not evidence of smart-money activity."}


# ---------------------------------------------------------------- trade plan
def trade_plan(df: pd.DataFrame, gauge: dict, capital: float = 10000.0,
               risk_pct: float = 1.0, rr: float = 2.0) -> dict:
    """
    Mechanical ATR-based trade TEMPLATE from the live window:
      direction = technical gauge verdict (Buy -> long, Sell -> short)
      entry     = last live price
      SL        = entry -/+ 1.5 x ATR(14)   (stop beyond the entry zone)
      TP        = entry +/- rr x 1.5 x ATR  (target beyond the stop)
      size      = capital x risk_pct / SL distance  (risk-first sizing)
    A teaching template, NOT financial advice — it contains no view beyond
    the gauge and the volatility already visible in the data.
    """
    high, low, close = df["High"], df["Low"], df["Close"]
    prev_close = close.shift(1)
    tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    atr = float(tr.rolling(14).mean().iloc[-1])
    entry = float(close.iloc[-1])

    verdict = gauge.get("verdict", "Neutral")
    direction = {"Buy": "LONG (buy)", "Sell": "SHORT (sell)"}.get(verdict)
    if direction is None or not atr or atr <= 0 or entry != entry:
        return {"valid": False, "reason": ("Gauge is Neutral — no directional edge to template."
                                           if verdict == "Neutral" else
                                           "ATR not computable on this window (too few bars)."),
                "entry": entry, "atr": atr}

    sl_dist, tp_dist = 1.5 * atr, rr * 1.5 * atr
    sign = 1 if verdict == "Buy" else -1
    sl = entry - sign * sl_dist
    tp = entry + sign * tp_dist
    risk_amount = capital * risk_pct / 100.0
    units = risk_amount / sl_dist
    notional = units * entry
    return {"valid": True, "direction": direction, "entry": entry, "sl": sl, "tp": tp,
            "sl_dist": sl_dist, "tp_dist": tp_dist, "atr": atr,
            "risk_amount": risk_amount, "units": units, "notional": notional,
            "leverage": notional / capital if capital else float("nan"),
            "rr": rr,
            "note": "Mechanical ATR template from the gauge verdict — stop beyond the entry, "
                    "target beyond the stop (RR %.1f:1). Not financial advice." % rr}
