"""LLM synthesis layer.

Turns a rule-based signal into a human-readable reasoning blurb for journaling/alerts.
This is *presentation only* — it never changes the decision (per CLAUDE.md).

Provider defaults to config.LLM_PROVIDER ('anthropic', 'groq', or 'template') and can be
overridden per call — the live loop pins 'template' so a bar close never costs an API
call. Any provider failure (missing key, network, SDK error) falls back to a
deterministic template, so the pipeline always produces reasoning and runs fully offline.
"""

import json
import os
import re

import config


def signal_from_row(row) -> dict:
    """Rebuild the signal dict that `_prompt_for`/`_template_reasoning` consume from a
    `signals` DB row. Votes and tally live inside indicators_json, not their own columns."""
    parsed = json.loads(row["indicators_json"] or "{}")
    return {
        "ticker": row["ticker"],
        "direction": row["direction"],
        "confidence": row["confidence"],
        "entry": row["entry"],
        "stop": row["stop"],
        "target": row["target"],
        "rr": row["rr"],
        "votes": parsed.get("votes", {}),
        "vote_tally": parsed.get("tally", {"bull": 0, "bear": 0, "neutral": 0}),
        "invalid": parsed.get("invalid", []),
    }


def _template_reasoning(signal: dict) -> str:
    """Deterministic, offline reasoning string assembled from the votes."""
    tally = signal["vote_tally"]
    votes = signal["votes"]
    direction = signal["direction"]

    if signal.get("invalid"):
        return (
            f"{signal['ticker']}: no votes were cast because these indicators could not be "
            f"computed: {', '.join(signal['invalid'])}. Standing aside."
        )

    if direction == "WAIT":
        return (
            f"{signal['ticker']}: indicators are split "
            f"({tally['bull']} bullish / {tally['bear']} bearish / {tally['neutral']} neutral) — "
            f"below the {round(config.CONFIDENCE_THRESHOLD * 100)}% agreement threshold or "
            f"insufficient reward:risk. Standing aside."
        )

    # Only the votes on the winning side actually support the chosen direction.
    side = "bull" if direction == "LONG" else "bear"
    supporting = [k for k, v in votes.items() if v == side]
    lean = "bullish" if direction == "LONG" else "bearish"
    return (
        f"{signal['ticker']} {direction} @ {signal['entry']} "
        f"(stop {signal['stop']}, target {signal['target']}, R:R {signal['rr']}). "
        f"{tally['bull']} bullish vs {tally['bear']} bearish votes give "
        f"{round(signal['confidence'] * 100)}% confidence. "
        f"Supporting signals: {', '.join(supporting)}. Net lean: {lean}."
    )


def _prompt_for(signal: dict) -> str:
    keys = ["ticker", "direction", "confidence", "entry", "stop", "target", "rr"]
    # Without valid inputs nobody voted; the stored tally is only a placeholder.
    keys += ["invalid"] if signal.get("invalid") else ["votes", "vote_tally"]
    facts = json.dumps({k: signal.get(k) for k in keys})
    if signal.get("invalid"):
        task = (
            "Explain in at most two sentences that this rule-based engine stood aside "
            "(WAIT) on this bar without voting, because the indicators listed under "
            "'invalid' could not be computed."
        )
    elif signal["direction"] == "WAIT":
        task = (
            "Explain in at most two sentences why this rule-based engine stood aside "
            "(WAIT) on this bar, referencing which indicator votes disagreed."
        )
    else:
        task = (
            "Explain in at most two sentences why this rule-based engine fired this "
            "signal, referencing the indicator votes that support it."
        )
    return (
        "You are summarizing a rule-based intraday trading signal for a personal trading "
        "journal. The decision has already been made by rules; you are not being asked to "
        "evaluate, agree with, or change it. Do not add price predictions or advice. "
        + task
        + " Reply with the explanation text only, no preamble and no JSON.\n\n"
        + "Signal: "
        + facts
    )


# Current Claude models think first, and that counts against max_tokens.
ANTHROPIC_MAX_TOKENS = 4096


def finished_text(message) -> str:
    """Text of a completed Claude answer. A saved explanation is final, so refuse a partial one."""
    if message.stop_reason != "end_turn":
        raise ValueError("unfinished response: %s" % message.stop_reason)
    text = "".join(b.text for b in message.content if b.type == "text").strip()
    if not text:
        raise ValueError("empty response")
    return text


def _groq_options(model: str) -> dict:
    """Only reasoning models accept reasoning_effort, and each family has values of its own."""
    if model.startswith("qwen/"):
        # Without this, qwen3.6 emits its <think> scratchpad into content.
        return {"max_tokens": 300, "reasoning_effort": "none"}
    if model.startswith("openai/gpt-oss"):
        return {"max_tokens": 1024, "reasoning_effort": "low"}  # cannot be switched off
    return {"max_tokens": 300}


def _anthropic_reasoning(signal: dict):
    from anthropic import Anthropic

    # synthesize() runs inside the live bar handler (live/trader.py), which is invoked
    # synchronously from the asyncio websocket callback — a slow/hung request here stalls
    # bar aggregation and exit checks for every ticker, so fail fast instead of retrying.
    client = Anthropic(timeout=10.0, max_retries=0)
    resp = client.messages.create(
        model=config.LLM_MODEL,
        max_tokens=ANTHROPIC_MAX_TOKENS,
        messages=[{"role": "user", "content": _prompt_for(signal)}],
    )
    return finished_text(resp), "anthropic:%s" % config.LLM_MODEL


def _groq_reasoning(signal: dict):
    from openai import OpenAI

    # Given a blank key, the SDK asks for OPENAI_API_KEY, which would not help here.
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        raise ValueError("GROQ_API_KEY is not set")

    # See _anthropic_reasoning: this also runs inside the live bar handler and must not
    # stall the event loop, so keep the timeout short and skip retries.
    client = OpenAI(
        api_key=api_key,
        base_url=config.GROQ_BASE_URL,
        timeout=10.0,
        max_retries=0,
    )
    resp = client.chat.completions.create(
        model=config.GROQ_MODEL,
        messages=[{"role": "user", "content": _prompt_for(signal)}],
        **_groq_options(config.GROQ_MODEL),
    )
    if resp.choices[0].finish_reason != "stop":
        raise ValueError("unfinished response: %s" % resp.choices[0].finish_reason)
    # Other reasoning models may put their scratchpad in front of the answer.
    text = re.sub(
        r"^\s*<think>.*?</think>", "", resp.choices[0].message.content or "", flags=re.S
    ).strip()
    if text.startswith("<think>"):
        raise ValueError("unfinished response: no answer after the scratchpad")
    if not text:
        raise ValueError("empty response")
    return text, "groq:%s" % config.GROQ_MODEL


def synthesize(signal: dict, provider: str = None) -> dict:
    """Attach `reasoning` and `synthesis_source` to the signal.

    Presentation only — never changes the decision. Any provider failure degrades to the
    offline template so the trading loop cannot be blocked by an API outage. Pass
    provider="template" to guarantee no network call and no spend.
    """
    provider = provider if provider is not None else config.LLM_PROVIDER
    try:
        if provider == "anthropic":
            text, source = _anthropic_reasoning(signal)
        elif provider == "groq":
            text, source = _groq_reasoning(signal)
        else:
            text, source = _template_reasoning(signal), "template"
    except Exception as exc:
        text = _template_reasoning(signal)
        source = "template (fell back from %s: %s)" % (provider, exc)

    signal["reasoning"] = text
    signal["synthesis_source"] = source
    return signal
