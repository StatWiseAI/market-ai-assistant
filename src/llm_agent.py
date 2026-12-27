"""
llm_agent.py
------------
Turns the structured market context (data_pipeline.py + indicators.py +
prompts.py) into a plain-language read, via the user's chosen AI provider.

Dual provider: Anthropic Claude (ANTHROPIC_API_KEY) or Google Gemini
(GEMINI_API_KEY) — whichever is configured; the app shows a selector when
both are. Both REST APIs are called via urllib (no SDK needed).

Returns a dict with keys: stance, confidence, key_factors, risks, summary.
Falls back to a safe "Neutral / Low confidence" response if the API call
or JSON parsing fails, so the Streamlit app never crashes.
"""

import json
import os
import urllib.error
import urllib.request

from src.prompts import SYSTEM_PROMPT, build_user_prompt

DEFAULT_MODEL = "claude-sonnet-5"
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash").strip()
ANTHROPIC_ENDPOINT = "https://api.anthropic.com/v1/messages"
GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def anthropic_key():
    return os.getenv("ANTHROPIC_API_KEY", "").strip()


def gemini_key():
    k = os.getenv("GEMINI_API_KEY", "").strip()
    if not k:
        try:
            k = str(st_secrets_get("GEMINI_API_KEY")).strip()
        except Exception:
            k = ""
    return k


def st_secrets_get(name):
    import streamlit as st  # noqa: PLC0415 — only needed when running inside Streamlit
    try:
        return st.secrets.get(name, "")  # type: ignore[attr-defined]
    except Exception:
        return ""


def available_providers():
    return [p for p, ok in (("anthropic", bool(anthropic_key())),
                            ("gemini", bool(gemini_key()))) if ok]


def _post_json(url, body, headers, timeout=45):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _call_anthropic(user_prompt, model):
    data = _post_json(ANTHROPIC_ENDPOINT,
                      {"model": model or DEFAULT_MODEL, "max_tokens": 500,
                       "system": SYSTEM_PROMPT,
                       "messages": [{"role": "user", "content": user_prompt}]},
                      {"x-api-key": anthropic_key(), "anthropic-version": "2023-06-01"})
    return "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")


def _call_gemini(user_prompt, _model):
    data = _post_json(GEMINI_ENDPOINT.format(model=GEMINI_MODEL),
                      {"system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                       "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                       "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1024}},
                      {"x-goog-api-key": gemini_key()})
    return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])


def get_ai_read(symbol_display: str, df, gauge: dict, economic_events=None,
                provider: str = "anthropic") -> dict:
    """Returns stance/confidence/key_factors/risks/summary from the chosen provider."""
    user_prompt = build_user_prompt(symbol_display, df, gauge, economic_events)
    try:
        if provider == "gemini":
            text = _call_gemini(user_prompt, GEMINI_MODEL)
        else:
            text = _call_anthropic(user_prompt, DEFAULT_MODEL)
        text = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        parsed = json.loads(text)
        for key in ("stance", "confidence", "key_factors", "risks", "summary"):
            if key not in parsed:
                raise ValueError(f"Missing key '{key}' in model response")
        return parsed

    except Exception as exc:  # noqa: BLE001
        return {
            "stance": "Neutral",
            "confidence": "Low",
            "key_factors": [],
            "risks": [f"AI read unavailable ({provider}): {exc}"],
            "summary": (
                "The AI assistant could not produce a read for this instrument "
                "right now. Check your API key and connection, then try again."
            ),
        }


if __name__ == "__main__":
    # Quick manual test:  python -m src.llm_agent   (requires an API key)
    from src.data_pipeline import fetch_ohlcv
    from src.indicators import aggregate_technical_gauge

    df = fetch_ohlcv("Apple")
    gauge = aggregate_technical_gauge(df)
    provs = available_providers()
    print("providers available:", provs)
    if provs:
        print(json.dumps(get_ai_read("Apple", df, gauge, provider=provs[0]), indent=2))
