"""
streamlit_app.py
-----------------
MarketPulse AI Assistant — LIVE market terminal + AI read.

Live features:
- Real-time data via yfinance (Yahoo feed), auto-refreshed every 60 s
- Embedded TradingView widget (the truly-live TradingView feed)
- Timeframes: 1m, 5m, 15m, 30m, 1h, 1d, 1wk
- Volume Profile (POC + value area), auto Fibonacci retracements,
  AMD phase heuristic, technical gauge, and the AI assistant
"""

import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from dotenv import load_dotenv

sys.path.append(str(Path(__file__).resolve().parent.parent))

import statwise_theme as swt

from src.config import SYMBOLS, TV_SYMBOLS, TV_INTERVALS, INTERVALS, DEFAULT_INTERVAL, DEFAULT_PERIOD, REFRESH_SECONDS, LOOKBACK_MAP
from src.data_pipeline import fetch_ohlcv
from src.tv_quotes import get_tv_quote
from src.indicators import aggregate_technical_gauge, compute_ema, compute_vwap
from src.advanced_analysis import volume_profile, fib_levels, amd_phases, trade_plan
from src.llm_agent import get_ai_read, available_providers
from src.evaluation import log_ai_read

load_dotenv()
swt.apply_skin("MarketPulse AI Assistant", page_icon="📈")

# --- auto-refresh: rerun the script every REFRESH_SECONDS so prices stay live ---
try:
    from streamlit_autorefresh import st_autorefresh
    st_autorefresh(interval=REFRESH_SECONDS * 1000, key="mp_live_refresh")
except Exception:
    st.sidebar.caption("Tip: `pip install streamlit-autorefresh` enables 60 s auto-refresh.")

BERLIN = ZoneInfo("Europe/Berlin")

# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
st.sidebar.title("📈 MarketPulse AI Assistant")
st.sidebar.caption("Live market terminal — TradingView chart, yfinance analytics, AI read")

symbol_display = st.sidebar.selectbox("Focus symbol", list(SYMBOLS.keys()))
_provs = available_providers()
if not _provs:
    _ai_hint = "⚙️ No AI key set (ANTHROPIC_API_KEY or GEMINI_API_KEY) — the AI read is offline; all market analytics stay live."
else:
    _default = _provs[0] if len(_provs) == 1 else st.sidebar.radio("AI provider", _provs, index=0, horizontal=True)
    _ai_hint = None
ai_provider = _default if _provs else None
_lb_name = st.sidebar.selectbox("Chart lookback", list(LOOKBACK_MAP.keys()), index=3,
                                help="How far back the chart reaches - 1 hour to full history. "
                                     "The bar size is chosen automatically (1m for hours, 5m/15m "
                                     "for days, 1h for months, 1d/1wk for years).")
_lb = LOOKBACK_MAP[_lb_name]
interval = st.sidebar.selectbox("Bar size (advanced override)", ["auto"] + INTERVALS, index=0,
                                help="Leave on auto. Incompatible bar/lookback pairs (e.g. 1m over "
                                     "1 year) fall back to daily data.")
if interval == "auto":
    yf_interval, resample_to = _lb["interval"], None
    tv_int, bar_label = _lb["tv"], _lb["interval"]
elif interval == "4h":
    yf_interval, resample_to = "1h", "4h"
    tv_int, bar_label = TV_INTERVALS.get("4h", "240"), "4h"
else:
    yf_interval, resample_to = interval, None
    tv_int, bar_label = TV_INTERVALS.get(interval, "15"), interval
yf_period = _lb["period"]

events_raw = st.sidebar.text_area(
    "Upcoming economic events (optional, one per line)",
    placeholder="e.g. Fri 14:30 UTC: US Non-Farm Payrolls",
)
economic_events = [line.strip() for line in events_raw.splitlines() if line.strip()] or None

colr1, colr2 = st.sidebar.columns(2)
manual_refresh = colr1.button("🔄 Refresh", use_container_width=True)
live_badge = colr2.markdown(f"🟢 **LIVE** · {REFRESH_SECONDS}s" if "st_autorefresh" in dir()
                            else "🟡 refresh manually")

st.sidebar.divider()
st.sidebar.caption(
    "⚠️ Research aid only. Not financial advice. The AI assistant does not "
    "place trades and does not guarantee future performance."
)

# ---------------------------------------------------------------------------
# Data: fetch FRESH every rerun (cache only 30 s so interactions stay fast)
# ---------------------------------------------------------------------------
@st.cache_data(ttl=30, show_spinner=False)
def _fetch(symbol_display: str, interval: str, period: str) -> pd.DataFrame:
    return fetch_ohlcv(symbol_display, interval=interval, period=period, use_cache=False)

try:
    with st.spinner(f"Fetching live data for {symbol_display}…"):
        raw = _fetch(symbol_display, yf_interval, yf_period)
        if resample_to and not raw.empty:
            df = raw.resample(resample_to).agg({"Open": "first", "High": "max", "Low": "min",
                                                "Close": "last", "Volume": "sum"}).dropna()
        elif not raw.empty and _lb["trim"]:
            df = raw[raw.index >= raw.index.max() - pd.Timedelta(_lb["trim"])]
        else:
            df = raw
        fetch_time = datetime.now(BERLIN)
except Exception as exc:  # noqa: BLE001
    st.error(f"Could not fetch data: {exc}")
    st.stop()

_delayed = yf_interval in ("1m", "5m", "15m", "30m", "1h", "4h")
st.caption(f"🕒 Fetched **{fetch_time.strftime('%d %b %Y %H:%M:%S')} Europe/Berlin** · "
           f"analytics feed: **Yahoo Finance** ({yf_period} of {yf_interval} bars"
           + (" — Yahoo can lag real time by up to ~15 min" if _delayed else "") + ") · "
           "chart: TradingView (real-time). **The TradingView tab is the true live price** — "
           "the header and gauge follow the Yahoo feed and can differ slightly from spot quotes "
           "on forex-factory etc. (exchange delays, futures vs spot).")

if df.empty:
    st.info("No data for this symbol/timeframe (market closed?) — try another timeframe.")
    st.stop()

# --- live price header -------------------------------------------------------
last = float(df["Close"].iloc[-1])
prev = float(df["Close"].iloc[-2]) if len(df) > 1 else last
chg, chg_pct = last - prev, (last / prev - 1) * 100 if prev else 0.0
_tvq = get_tv_quote(TV_SYMBOLS.get(symbol_display, ""))
_hdr = st.columns([1.2, 1, 1, 1, 1.4])
if _tvq:
    _hdr[0].metric(f"💰 {symbol_display} — LIVE · TradingView", f"{_tvq['close']:,.2f}",
                   delta=f"{_tvq['chg_pct']:+.2f}% (1 day)")
    st.caption(f"Headline price: **TradingView real-time** for {TV_SYMBOLS[symbol_display]}. "
               f"Analytics below (gauge, VWAP, volume profile, trade plan) are computed from the "
               f"Yahoo {yf_interval} feed (last bar {last:,.2f}, can lag ~15 min) — the small gap "
               f"vs the headline is the feed delay / spot-vs-futures basis.")
else:
    _hdr[0].metric(f"💰 {symbol_display} · Yahoo feed", f"{last:,.2f}",
                   delta=f"{chg:+,.2f} ({chg_pct:+.2f}%)")
    st.caption("TradingView quote unavailable right now — header shows the Yahoo analytics price "
               "(may lag real time). The TradingView chart tab remains live.")
_hdr[1].metric("Window high", f"{df['High'].max():,.2f}")
_hdr[2].metric("Window low", f"{df['Low'].min():,.2f}")
_hdr[3].metric("Bars loaded", f"{len(df):,}")
with _hdr[4]:
    st.markdown(f"<div class='sw-note' style='padding:8px 12px'><b>🟢 LIVE</b> · refreshed "
                f"{fetch_time.strftime('%H:%M:%S')} Berlin · auto every {REFRESH_SECONDS}s</div>",
                unsafe_allow_html=True)
st.divider()

st.title(f"{symbol_display} — {_lb_name} window · {bar_label} bars")

# ---------------------------------------------------------------------------
# Row 1: price chart + gauge
# ---------------------------------------------------------------------------
col_chart, col_gauge = st.columns([2, 1])
gauge = aggregate_technical_gauge(df)

with col_chart:
    fig = go.Figure(data=[go.Candlestick(
        x=df.index, open=df["Open"], high=df["High"], low=df["Low"], close=df["Close"],
        increasing_line_color=swt.NAVY, decreasing_line_color=swt.ORANGE,
    )])
    fig.update_layout(height=400, margin=dict(l=10, r=10, t=30, b=10),
                      xaxis_rangeslider_visible=False,
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    st.plotly_chart(fig, use_container_width=True)

with col_gauge:
    st.subheader("Technical Gauge")
    verdict_color = {"Buy": "🟢", "Sell": "🔴", "Neutral": "🟡"}[gauge["verdict"]]
    st.metric("Verdict", f"{verdict_color} {gauge['verdict']}")
    st.caption(f"Buy votes: {gauge['buy']} · Sell votes: {gauge['sell']} · Neutral: {gauge['neutral']}")
    st.caption("⚠️ Gauge and all indicator tabs are computed from the **Yahoo feed shown above** — if that lags real time, the verdict lags with it. Cross-check live quotes in the TradingView tab.")
    with st.expander("Indicator breakdown"):
        for name, vote in gauge["details"].items():
            st.write(f"**{name}:** {vote}")
        st.write(f"**RSI(14):** {gauge['latest_values']['rsi']:.1f}")

st.divider()

# ---------------------------------------------------------------------------
# Row 2: the live analysis tabs
# ---------------------------------------------------------------------------
tab_price, tab_tv, tab_vp, tab_fib, tab_amd, tab_tp, tab_ai = st.tabs(
    ["🕯 EMA Trend", "📡 TradingView Live", "📊 Volume Profile",
     "📐 Fibonacci", "🧭 AMD Phases", "🎯 Trade Plan", "🤖 AI Read"])

with tab_price:
    fig = go.Figure(data=[go.Candlestick(
        x=df.index, open=df["Open"], high=df["High"], low=df["Low"], close=df["Close"],
        increasing_line_color=swt.NAVY, decreasing_line_color=swt.ORANGE, name="Price")])
    for w, col in [(20, swt.PALETTE[2]), (50, swt.PALETTE[3])]:
        fig.add_scatter(x=df.index, y=compute_ema(df["Close"], w), name=f"EMA{w}",
                        line=dict(width=1.5, color=col))
    if yf_interval in ("1m", "5m", "15m", "30m", "1h") and (df["Volume"] > 0).any():
        try:
            fig.add_scatter(x=df.index, y=compute_vwap(df), name="VWAP",
                            line=dict(width=2.2, color=swt.ORANGE, dash="dot"))
        except Exception:
            pass
    fig.update_layout(height=420, xaxis_rangeslider_visible=False,
                      margin=dict(l=10, r=10, t=30, b=10),
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      legend=dict(orientation="h", y=1.1, x=0))
    st.plotly_chart(fig, use_container_width=True)
    st.caption("Candles with EMA 20/50 and — on intraday windows — session-anchored **VWAP** (orange, dotted): the volume-weighted average price since the last daily open; price above VWAP = bullish session bias, below = bearish.")

with tab_tv:
    st.caption("The embedded **TradingView** chart below is a genuine live TradingView feed "
               "(independent of yfinance). Use its own toolbar to switch timeframes, "
               "indicators and drawing tools.")
    from streamlit.components.v1 import html as st_html
    tv_sym = TV_SYMBOLS.get(symbol_display, "NASDAQ:AAPL")
    widget = f"""<!-- TradingView Widget -->
    <div class="tradingview-widget-container" style="height:520px;">
      <iframe src="https://s.tradingview.com/widgetembed/?symbol={tv_sym}&interval={tv_int}&theme=light&style=candles&timezone=Etc%2FUTC&hide_side_toolbar=0&withdateranges=1&studies=RSI%40tv-basicstudies" style="width:100%;height:100%;border:0;" allowtransparency="true" allowfullscreen></iframe>
    </div>"""
    st_html(widget, height=520)
    st.caption(f"Symbol: {tv_sym} · default interval: {bar_label} · RSI study preloaded. Change both in the TradingView toolbar.")

with tab_vp:
    vp = volume_profile(df, bins=24)
    c1, c2, c3 = st.columns(3)
    c1.metric("POC (point of control)", f"{vp['poc']:.2f}" if vp["poc"] == vp["poc"] else "n/a")
    c2.metric("Value area low", f"{vp['value_area'][0]:.2f}" if vp["value_area"][0] == vp["value_area"][0] else "n/a")
    c3.metric("Value area high", f"{vp['value_area'][1]:.2f}" if vp["value_area"][1] == vp["value_area"][1] else "n/a")
    prof = vp["profile"]
    # Volume profile OVERLAID on the candles: candles share the y (price) axis,
    # horizontal volume bars sit in a right-margin panel on their own x axis.
    fig = go.Figure(data=[go.Candlestick(
        x=df.index, open=df["Open"], high=df["High"], low=df["Low"], close=df["Close"],
        increasing_line_color=swt.NAVY, decreasing_line_color=swt.ORANGE, name="Price")])
    fig.add_trace(go.Bar(x=prof["volume"], y=prof["price"], orientation="h",
                         xaxis="x2", yaxis="y", marker_color="rgba(228,103,38,0.55)",
                         name="Volume profile", hoverinfo="skip"))
    fig.add_hline(y=vp["poc"], line=dict(color="#C44242", width=1.6, dash="dash"),
                  annotation_text="POC", annotation_font_size=10)
    va_lo, va_hi = vp["value_area"]
    if va_lo == va_lo and va_hi == va_hi:
        fig.add_hrect(y0=va_lo, y1=va_hi, fillcolor="rgba(30,76,110,0.08)", line_width=0,
                      annotation_text="value area (70%)", annotation_position="top left",
                      annotation_font_size=10)
    fig.update_layout(height=440, xaxis_rangeslider_visible=False,
                      margin=dict(l=10, r=10, t=30, b=10),
                      xaxis=dict(domain=[0, 0.80]),
                      xaxis2=dict(domain=[0.82, 1.0], title="Volume"),
                      yaxis_title="Price",
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      legend=dict(orientation="h", y=1.08, x=0))
    st.plotly_chart(fig, use_container_width=True)
    st.caption("Volume Profile overlaid on the candles: the horizontal bars (right panel) share "
               "the price axis, so each volume level reads directly against the price action. The POC "
               "marks where the most volume changed hands; the shaded 70% value area brackets it. "
               "Descriptive, not predictive.")

with tab_fib:
    fib = fib_levels(df, lookback=min(len(df), 120))
    fig = go.Figure(data=[go.Candlestick(
        x=df.index, open=df["Open"], high=df["High"], low=df["Low"], close=df["Close"],
        increasing_line_color=swt.NAVY, decreasing_line_color=swt.ORANGE, name="Price")])
    colors = ["#C44242", "#D9A03C", "#3E8E7E", "#7C5CBF", "#4A90A4"]
    for (label, lvl), col in zip(fib["levels"].items(), colors):
        fig.add_hline(y=lvl, line=dict(color=col, width=1.2, dash="dot"),
                      annotation_text=f"fib {label}", annotation_font_size=10)
    fig.update_layout(height=440, xaxis_rangeslider_visible=False,
                      margin=dict(l=10, r=10, t=30, b=10),
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    st.plotly_chart(fig, use_container_width=True)
    c1, c2 = st.columns(2)
    with c1:
        st.markdown(f"Swing high **{fib['swing_high']:.2f}** · swing low **{fib['swing_low']:.2f}** — {fib['direction']}.")
    with c2:
        st.markdown(" · ".join(f"**{k}** {v:.2f}" for k, v in fib["levels"].items()))
    st.caption("Auto retracement levels from the visible swing high/low (last 120 bars). "
               "Fibonacci levels are widely watched reference points, not trading signals.")

with tab_amd:
    st.caption(amd_phases(df)["note"])
    segs = amd_phases(df)["segments"]
    if segs is None or segs.empty or len(df) < 12:
        st.info("Not enough bars in this window for the AMD segmentation — pick a longer lookback.")
    else:
        st.dataframe(segs, use_container_width=True, hide_index=True)
        counts = segs["phase"].str.split(" ").str[0].value_counts()
        st.caption("Phase counts in this window: " + ", ".join(f"**{k}** {v}" for k, v in counts.items())
                   + ". Accumulation = range with low volume; manipulation = raid through a prior "
                   "extreme that fails; distribution = volume-backed expansion move. Heuristic only.")

with tab_tp:
    st.caption("A mechanical, risk-first trade TEMPLATE derived from the live window — "
               "not financial advice, and it predicts nothing. It exists so every suggestion "
               "you test has explicit risk numbers attached.")
    c1, c2, c3 = st.columns(3)
    capital = c1.number_input("Account capital", min_value=100.0, value=10000.0, step=500.0)
    risk_pct = c2.number_input("Risk per trade (% of capital)", min_value=0.1, max_value=10.0,
                               value=1.0, step=0.1, help="Standard practice: 0.5–2%.")
    rr = c3.selectbox("Reward:Risk", [1.0, 1.5, 2.0, 3.0], index=2)

    plan = trade_plan(df, gauge, capital=float(capital), risk_pct=float(risk_pct), rr=float(rr))
    if not plan.get("valid"):
        st.warning(plan["reason"])
    else:
        m1, m2, m3, m4 = st.columns(4)
        sign = 1 if "LONG" in plan["direction"] else -1
        m1.metric("Entry (live price)", f"{plan['entry']:,.2f}")
        m2.metric("🛑 Stop loss", f"{plan['sl']:,.2f}", delta=f"{sign * plan['sl_dist']:+,.2f} from entry",
                  delta_color="inverse")
        m3.metric("🎯 Take profit", f"{plan['tp']:,.2f}", delta=f"{sign * plan['tp_dist']:+,.2f} from entry")
        m4.metric("Size (units)", f"{plan['units']:,.4g}",
                  help="units = (capital × risk%) ÷ stop distance. For gold in USD, units ≈ troy oz.")
        k1, k2, k3 = st.columns(3)
        k1.metric("Risk amount", f"{plan['risk_amount']:,.2f}")
        k2.metric("Position notional", f"{plan['notional']:,.2f}")
        k3.metric("Implied leverage", f"{plan['leverage']:.2f}×",
                  help="notional ÷ capital. Above 1.0 means the position exceeds your cash — "
                       "reduce size or accept margin.")
        fig = go.Figure(data=[go.Candlestick(
            x=df.index, open=df["Open"], high=df["High"], low=df["Low"], close=df["Close"],
            increasing_line_color=swt.NAVY, decreasing_line_color=swt.ORANGE, name="Price")])
        for lvl, col, lab in [(plan["entry"], swt.PALETTE[2], "Entry"),
                              (plan["sl"], "#C44242", "Stop loss"),
                              (plan["tp"], "#3E8E7E", "Take profit")]:
            fig.add_hline(y=lvl, line=dict(color=col, width=1.6, dash="dash"),
                          annotation_text=lab, annotation_font_size=11)
        fig.update_layout(height=380, xaxis_rangeslider_visible=False,
                          margin=dict(l=10, r=10, t=30, b=10),
                          paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(fig, use_container_width=True)
        st.caption(plan["note"] + " The plan recalculates on every live refresh — a static "
                   "trading decision should be written down, not re-derived each minute.")

# ---------------------------------------------------------------------------
# Row 3: AI assistant (unchanged logic)
# ---------------------------------------------------------------------------
with tab_ai:
    st.subheader("🤖 Ask the AI Assistant")
    st.caption(
        "The assistant reads the same price and technical data shown above (plus "
        "any economic events you listed) and returns a plain-language read. "
        "It does not use any information beyond what's on this page."
    )

    if st.button("Get AI read", type="primary"):
        if not ai_provider:
            st.error(
                "No AI provider key found. Add ANTHROPIC_API_KEY or GEMINI_API_KEY to a .env "
                "file locally, or to your app's Secrets if deployed on Streamlit Community "
                "Cloud. See STUDENT_GUIDE.md."
            )
        else:
            with st.spinner("Thinking..."):
                result = get_ai_read(symbol_display, df, gauge, economic_events)
                log_ai_read(current_symbol, result, close_price=float(df["Close"].iloc[-1]))
                st.session_state.ai_result = result

    result = st.session_state.get("ai_result")
    if result:
        stance_color = {"Bullish": "🟢", "Bearish": "🔴", "Neutral": "🟡"}.get(result["stance"], "⚪")
        c1, c2 = st.columns(2)
        c1.metric("Stance", f"{stance_color} {result['stance']}")
        c2.metric("Confidence", result["confidence"])

        st.write("**Summary**")
        st.write(result["summary"])

        kf_col, risk_col = st.columns(2)
        with kf_col:
            st.write("**Key factors**")
            for factor in result.get("key_factors", []):
                st.write(f"- {factor}")
        with risk_col:
            st.write("**Risks**")
            for risk in result.get("risks", []):
                st.write(f"- {risk}")

        st.caption(
            "This is a research aid generated by a language model, not financial "
            "advice, and not an instruction to trade."
        )

st.markdown("<div style='text-align:center;color:#8899a6;font-size:.8rem;padding:10px 0 20px'>📊 Built by <b>StatWise AI</b> · statwiseai.com · Business analytics &amp; AI agents</div>", unsafe_allow_html=True)
