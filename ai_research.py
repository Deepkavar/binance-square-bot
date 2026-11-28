"""Multi-AI model consensus research and Binance Square Spot post generator."""

import json
import random
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Tuple

import requests

from binance_square_client import FORBIDDEN_DERIVATIVE_TERMS, validate_post_compliance
from market_research import format_price, round_price


def _strip_forbidden_terms(text: str) -> str:
    """Sanitize text so no futures/options/leverage phrases leak into posts."""
    cleaned = text
    for pat in FORBIDDEN_DERIVATIVE_TERMS:
        cleaned = re.sub(pat, "Spot", cleaned, flags=re.IGNORECASE)
    return cleaned


def _call_gemini(api_key: str, model: str, prompt: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    resp = requests.post(
        url,
        json={"contents": [{"parts": [{"text": prompt}]}]},
        timeout=25,
    )
    resp.raise_for_status()
    data = resp.json()
    return data["candidates"][0]["content"]["parts"][0]["text"]


def _call_openai_compatible(url: str, api_key: str, model: str, prompt: str, extra_headers: Optional[Dict[str, str]] = None) -> str:
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    if extra_headers:
        headers.update(extra_headers)
    resp = requests.post(
        url,
        headers=headers,
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": "You are a disciplined Spot-only crypto technical analyst writing concise Binance Square posts. Never recommend futures, options, or leverage."},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.55,
        },
        timeout=25,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def _call_anthropic(api_key: str, model: str, prompt: str) -> str:
    resp = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "max_tokens": 700,
            "messages": [{"role": "user", "content": prompt}],
        },
        timeout=25,
    )
    resp.raise_for_status()
    return resp.json()["content"][0]["text"]


def query_provider(provider: str, cfg: Dict[str, Any], prompt: str) -> Tuple[str, str]:
    """Query a single AI provider and return (provider_label, response_text)."""
    key = (cfg.get("api_key") or "").strip()
    model = (cfg.get("model") or "").strip()
    if not key:
        raise ValueError(f"{provider} API key missing")

    if provider == "gemini":
        return f"Gemini ({model})", _call_gemini(key, model or "gemini-2.5-flash", prompt)
    if provider == "openai":
        return f"OpenAI ({model})", _call_openai_compatible(
            "https://api.openai.com/v1/chat/completions", key, model or "gpt-4o-mini", prompt
        )
    if provider == "deepseek":
        return f"DeepSeek ({model})", _call_openai_compatible(
            "https://api.deepseek.com/v1/chat/completions", key, model or "deepseek-chat", prompt
        )
    if provider == "groq":
        return f"Groq ({model})", _call_openai_compatible(
            "https://api.groq.com/openai/v1/chat/completions", key, model or "llama-3.3-70b-versatile", prompt
        )
    if provider == "openrouter":
        return f"OpenRouter ({model})", _call_openai_compatible(
            "https://openrouter.ai/api/v1/chat/completions",
            key,
            model or "google/gemini-2.5-flash",
            prompt,
            extra_headers={"HTTP-Referer": "http://localhost:5055", "X-Title": "Binance Square Bot"},
        )
    if provider == "anthropic":
        return f"Claude ({model})", _call_anthropic(key, model or "claude-3-5-haiku-latest", prompt)
    raise ValueError(f"Unsupported AI provider: {provider}")


def _extract_json_block(text: str) -> Optional[Dict[str, Any]]:
    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except Exception:
        return None


def _run_multi_ai_consensus(settings: Dict[str, Any], prompt: str) -> List[Tuple[str, str]]:
    """Run all enabled AI providers in parallel and collect responses."""
    providers = settings.get("ai_providers", {})
    active = [
        (name, pcfg)
        for name, pcfg in providers.items()
        if pcfg.get("enabled") and (pcfg.get("api_key") or "").strip()
    ]
    if not active:
        return []

    if settings.get("ai_consensus_mode") == "single_primary":
        active = active[:1]

    responses: List[Tuple[str, str]] = []
    with ThreadPoolExecutor(max_workers=min(4, len(active))) as pool:
        futures = {pool.submit(query_provider, name, pcfg, prompt): name for name, pcfg in active}
        for fut in as_completed(futures):
            try:
                responses.append(fut.result())
            except Exception:
                continue
    return responses


def _validate_ai_levels(setup: Dict[str, Any], candidate: Dict[str, Any]) -> Dict[str, float]:
    """Use AI-suggested price levels only if strictly valid relative to live Spot price."""
    tick = setup.get("tick_size")
    px = setup["live_price"]
    try:
        bl = round_price(float(candidate["buy_low"]), tick)
        bh = round_price(float(candidate["buy_high"]), tick)
        t1 = round_price(float(candidate["target_1"]), tick)
        t2 = round_price(float(candidate["target_2"]), tick)
        t3 = round_price(float(candidate["target_3"]), tick)
        sl = round_price(float(candidate["stop_loss"]), tick)
        if (
            0 < sl < bl <= bh < t1 < t2 < t3
            and bl >= px * 0.88
            and bh <= px * 1.05
            and t3 <= px * 1.28
        ):
            return {
                "buy_low": bl,
                "buy_high": bh,
                "target_1": t1,
                "target_2": t2,
                "target_3": t3,
                "stop_loss": sl,
            }
    except Exception:
        pass
    return {
        "buy_low": setup["buy_low"],
        "buy_high": setup["buy_high"],
        "target_1": setup["target_1"],
        "target_2": setup["target_2"],
        "target_3": setup["target_3"],
        "stop_loss": setup["stop_loss"],
    }


def _build_template_spot_post(
    setup: Dict[str, Any],
    levels: Dict[str, float],
    news_context: List[Dict[str, Any]],
) -> str:
    """Create varied, Binance-Square-creator-style Spot Buy & Sell Target post."""
    sym = setup["symbol"]
    tick = setup.get("tick_size")
    px_str = format_price(setup["live_price"], tick)
    bl_str = format_price(levels["buy_low"], tick)
    bh_str = format_price(levels["buy_high"], tick)
    t1_str = format_price(levels["target_1"], tick)
    t2_str = format_price(levels["target_2"], tick)
    t3_str = format_price(levels["target_3"], tick)
    sl_str = format_price(levels["stop_loss"], tick)

    headline_note = ""
    matching_news = [
        txt for n in news_context
        for txt in [(n.get("topic") or n.get("title") or "").strip()]
        if txt and sym in txt.upper()
    ]
    if matching_news:
        headline_note = f"📰 Catalyst: {matching_news[0][:110]}\n"
    elif setup.get("cmc_trending"):
        headline_note = f"🔥 ${sym} is trending on CoinMarketCap with strong 15m Spot volume.\n"

    hooks = [
        f"🚨 ${sym} / USDT — 15m SPOT TRADE SETUP 📊",
        f"⚡ ${sym} Spot Watchlist — Clean 15m Accumulation Zone 🔍",
        f"📈 ${sym} / USDT Spot Signal (15m Chart Structure) 🎯",
        f"💎 ${sym} Spot Accumulation & Targets — 15m Timeframe",
    ]
    hook = random.choice(hooks)

    risk_notes = [
        "Scale out gradually at TP1 & TP2, then trail SL to entry. Spot holding only — patience pays!",
        "Use Spot Limit / OCO orders. Never chase green candles; enter strictly inside the Buy Range.",
        "Book partial profits at Target 1 & Target 2 and protect capital with strict Spot Stop-Loss.",
    ]

    text = (
        f"{hook}\n\n"
        f"Coin: ${sym} (SPOT ONLY | Pure Spot Accumulation)\n"
        f"Live Price: ${px_str} ({setup['pct_24h']:+.2f}% 24h)\n"
        f"Setup: {setup['trend_label']} | RSI(14): {setup['rsi14']} | TV 15m: {setup['tv_rating_label']}\n\n"
        f"🟢 Buy Range: ${bl_str} – ${bh_str}\n\n"
        f"🎯 Target 1: ${t1_str}\n"
        f"🎯 Target 2: ${t2_str}\n"
        f"🎯 Target 3: ${t3_str}\n\n"
        f"🛑 Stop-Loss: ${sl_str}\n\n"
        f"{headline_note}"
        f"💡 Plan: {random.choice(risk_notes)}\n"
        f"⚠️ Educational Spot analysis only (DYOR, NFA).\n\n"
        f"#{sym} #BinanceSpot #Crypto"
    )
    return validate_post_compliance(_strip_forbidden_terms(text), coin_symbol=sym, spot_only=True)


def compose_spot_signal_post(
    setup: Dict[str, Any],
    news_context: List[Dict[str, Any]],
    settings: Dict[str, Any],
    idea_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compose a Spot Buy/Sell Target post using enabled AI models + Quant validation."""
    sym = setup["symbol"]
    ai_models_used = ["Quant-15m-Engine"]
    levels = {
        "buy_low": setup["buy_low"],
        "buy_high": setup["buy_high"],
        "target_1": setup["target_1"],
        "target_2": setup["target_2"],
        "target_3": setup["target_3"],
        "stop_loss": setup["stop_loss"],
    }

    news_lines = "\n".join(
        f"- [{n.get('source', 'news')}] {n.get('topic') or n.get('title', '')}" for n in news_context[:5]
    )
    idea_note = f"\nUser/Internet Idea Focus: {idea_context['topic']} ({idea_context.get('notes', '')})" if idea_context else ""

    prompt = f"""Analyze this Binance SPOT pair on the 15-minute chart and write a high-clarity Binance Square post.
STRICT RULES:
1. SPOT ONLY — NEVER mention futures, perpetuals, leverage, 10x, margin, or options.
2. Tag the coin with $ symbol before its ticker: ${sym}.
3. Include Buy Range, Target 1, Target 2, Target 3, and Stop-Loss.
4. Keep total post under 950 characters with AT MOST 3 hashtags (avoid #1 rank syntax), punchy like top Binance Square creators.

Market Data (Binance Spot 15m):
- Pair: {setup['pair']} | Live Price: {setup['live_price']} | 24h: {setup['pct_24h']}%
- EMA20: {setup['ema20']} | EMA50: {setup['ema50']} | RSI(14): {setup['rsi14']} | Vol Ratio: {setup['vol_ratio']}x
- TradingView 15m Rating: {setup['tv_rating_label']} ({setup['tv_recommend_15m']})
- 15m Swing Low: {setup['swing_low']} | 15m Swing High: {setup['swing_high']}
- Baseline Quant Levels: Buy {levels['buy_low']}-{levels['buy_high']}, T1 {levels['target_1']}, T2 {levels['target_2']}, T3 {levels['target_3']}, SL {levels['stop_loss']}
{idea_note}

Recent News/Market Context:
{news_lines}

Reply ONLY with valid JSON:
{{
  "buy_low": number,
  "buy_high": number,
  "target_1": number,
  "target_2": number,
  "target_3": number,
  "stop_loss": number,
  "research_summary": "1-2 sentence technical & sentiment rationale",
  "post_text": "final Binance Square post text with ${sym}, Buy Range, Target 1, Target 2, Target 3, Stop-Loss, Spot Only note, and hashtags"
}}"""

    ai_results = _run_multi_ai_consensus(settings, prompt)
    research_summary = (
        f"15m {setup['trend_label']} on Binance Spot | EMA20={setup['ema20']} | "
        f"RSI14={setup['rsi14']} | TV 15m={setup['tv_rating_label']} | Vol={setup['vol_ratio']}x"
    )
    post_text = ""

    if ai_results:
        parsed_candidates = []
        for label, raw_txt in ai_results:
            ai_models_used.append(label)
            parsed = _extract_json_block(raw_txt)
            if parsed:
                parsed_candidates.append((label, parsed))

        if parsed_candidates:
            # Average validated price targets across consensus models when multiple respond
            valid_sets = [_validate_ai_levels(setup, p) for _, p in parsed_candidates]
            tick = setup.get("tick_size")
            avg_levels = {
                k: round_price(sum(v[k] for v in valid_sets) / len(valid_sets), tick)
                for k in ["buy_low", "buy_high", "target_1", "target_2", "target_3", "stop_loss"]
            }
            levels = _validate_ai_levels(setup, avg_levels)
            lead_parsed = parsed_candidates[0][1]
            if lead_parsed.get("research_summary"):
                research_summary = str(lead_parsed["research_summary"])[:320]
            candidate_text = str(lead_parsed.get("post_text") or "")
            if all(k in candidate_text.lower() for k in ["target 1", "target 2", "target 3", "stop"]):
                try:
                    post_text = validate_post_compliance(_strip_forbidden_terms(candidate_text), sym, True)
                except Exception:
                    post_text = ""

    if not post_text:
        post_text = _build_template_spot_post(setup, levels, news_context)

    return {
        "symbol": sym,
        "pair": setup["pair"],
        "levels": levels,
        "body_text": post_text,
        "ai_models_used": ai_models_used,
        "research_summary": research_summary,
    }


def compose_insight_post(
    idea: Dict[str, Any],
    market_snapshot: List[Dict[str, Any]],
    news_context: List[Dict[str, Any]],
    settings: Dict[str, Any],
) -> Dict[str, Any]:
    """Compose a Market Insight / Top Creator / News / User Idea post (the 20% non-signal slice)."""
    coin = (idea.get("coin_symbol") or "BTC").upper().lstrip("$")
    topic = idea.get("topic") or "Crypto Spot Market Pulse & Smart Accumulation"
    notes = idea.get("notes") or ""
    source = idea.get("source") or "internet"

    ai_models_used = ["MultiSource-Research"]
    top_movers = ", ".join(
        f"{m['symbol']} (${format_price(m['live_price'], m.get('tick_size'))}, {m['pct_24h']:+.1f}%)"
        for m in market_snapshot[:4]
    )
    headlines = "\n".join(f"- {n.get('topic') or n.get('title', '')}" for n in news_context[:4])

    prompt = f"""Write an engaging Binance Square post based on this topic/idea.
STRICT RULES:
1. SPOT market focus only — NEVER recommend futures, leverage, or options.
2. Tag only the main coin with $ symbol (${coin}); max 3 $COIN tags total.
3. Concise, creator-grade formatting (under 850 characters, max 3 hashtags), insightful, and actionable for Spot investors.

Topic/Idea ({source}): {topic}
Notes: {notes}
Live Spot Watchlist: {top_movers}
Market Headlines:
{headlines}

Reply ONLY with valid JSON:
{{
  "research_summary": "1-sentence synthesis",
  "post_text": "final Binance Square post with ${coin} tag and hashtags"
}}"""

    ai_results = _run_multi_ai_consensus(settings, prompt)
    body_text = ""
    summary = f"Market Insight synthesized from {source}: {topic[:160]}"

    if ai_results:
        for label, raw_txt in ai_results:
            ai_models_used.append(label)
            parsed = _extract_json_block(raw_txt)
            if parsed and parsed.get("post_text"):
                try:
                    body_text = validate_post_compliance(_strip_forbidden_terms(parsed["post_text"]), coin, True)
                    if parsed.get("research_summary"):
                        summary = str(parsed["research_summary"])[:300]
                    break
                except Exception:
                    continue

    if not body_text:
        matching = [m for m in market_snapshot if m["symbol"] == coin]
        price_line = ""
        if matching:
            m0 = matching[0]
            price_line = f"📊 ${coin} Spot Price: ${format_price(m0['live_price'], m0.get('tick_size'))} ({m0['pct_24h']:+.2f}% 24h | 15m RSI: {m0['rsi14']})\n\n"

        notes_line = f"🔎 Key Takeaway: {notes[:240]}\n\n" if notes else ""
        watchlist_line = f"👀 Liquid Spot Radar: {top_movers}\n\n" if top_movers else ""
        body_text = validate_post_compliance(
            _strip_forbidden_terms(
                f"🧠 Crypto Market Pulse — ${coin} Spotlight\n\n"
                f"📌 {topic[:220]}\n\n"
                f"{price_line}"
                f"{notes_line}"
                f"{watchlist_line}"
                f"💡 Strategy: Stick to Spot accumulation near strong 15m support levels & manage risk patiently. DYOR!\n\n"
                f"#{coin} #BinanceSquare #Crypto"
            ),
            coin_symbol=coin,
            spot_only=True,
        )

    return {
        "symbol": coin,
        "pair": f"{coin}USDT",
        "body_text": body_text,
        "ai_models_used": ai_models_used,
        "research_summary": summary,
    }
