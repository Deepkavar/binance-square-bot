"""APScheduler 15-minute automation runner, 80/20 quota balancer, and live target tracker."""

import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from apscheduler.schedulers.background import BackgroundScheduler

import ai_research
import binance_square_client as sq_client
import chart_generator
import config
import database as db
import market_research

_scheduler: Optional[BackgroundScheduler] = None
_run_lock = threading.Lock()
JOB_ID = "binance_square_15m_job"


def _compute_next_run_iso(minutes: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


def _decide_post_type(stats: Dict[str, Any], settings: Dict[str, Any]) -> str:
    """Maintain >=80% Spot Buy/Sell Target posts and ~20% Market Insights/Ideas."""
    published = stats["published_today"]
    spot_count = stats["spot_signals_today"]
    target_ratio = float(settings.get("spot_signal_ratio", 0.80))

    high_idea = db.get_next_queued_idea(prefer_high_only=True)
    if high_idea:
        mode = high_idea.get("post_mode", "auto")
        if mode == "spot_signal":
            return "spot_signal"
        if mode == "insight":
            return "user_idea"
        # Auto mode on high priority idea: honor user idea cleanly
        return "user_idea"

    if published == 0:
        return "spot_signal"

    current_ratio = spot_count / max(1, published)
    if current_ratio < target_ratio or (published % 5) < 4:
        return "spot_signal"
    return "market_insight"


def run_single_cycle(
    force_type: Optional[str] = None,
    preferred_symbol: Optional[str] = None,
    idea_id: Optional[int] = None,
    dry_run_override: Optional[bool] = None,
    trigger_source: str = "scheduler",
) -> Dict[str, Any]:
    """Execute one full research -> chart -> publish/dry-run cycle safely."""
    if not _run_lock.acquire(blocking=False):
        return {"ok": False, "error": "Another post generation cycle is currently running."}

    active_post_type = force_type or "spot_signal"
    active_symbol = (preferred_symbol or "UNKNOWN").upper().lstrip("$")
    try:
        settings = config.load_settings()
        stats = db.get_daily_stats()
        is_dry_run = settings.get("dry_run_mode", False) if dry_run_override is None else dry_run_override

        daily_cap = min(int(settings.get("daily_target_posts", 96)), int(settings.get("daily_hard_limit", 100)))
        if not is_dry_run and stats["published_today"] >= daily_cap:
            msg = f"Daily target/limit reached ({stats['published_today']}/{daily_cap}). Skipping live post until UTC rollover."
            db.log_activity("WARN", "quota", msg)
            return {"ok": False, "error": msg, "quota_reached": True}

        api_key = (settings.get("binance_square_api_key") or "").strip()
        if not is_dry_run and not api_key:
            msg = "Missing Binance Square OpenAPI key in settings."
            db.log_activity("ERROR", "auth", msg)
            return {"ok": False, "error": msg}

        chosen_idea: Optional[Dict[str, Any]] = None
        if idea_id is not None:
            for item in db.get_ideas(status="all", limit=100):
                if item["id"] == idea_id:
                    chosen_idea = item
                    break

        post_type = force_type or _decide_post_type(stats, settings)
        active_post_type = post_type
        if chosen_idea and not force_type:
            if chosen_idea.get("post_mode") == "spot_signal":
                post_type = "spot_signal"
            else:
                post_type = "user_idea" if chosen_idea.get("source") == "user" else "market_insight"
            if not preferred_symbol and chosen_idea.get("coin_symbol"):
                preferred_symbol = chosen_idea["coin_symbol"]

        # Gather multi-source news & market context
        sources_cfg = settings.get("research_sources", {})
        news_context = market_research.discover_internet_ideas(sources_cfg)
        cooldown_n = int(settings.get("coin_cooldown_posts", 80))
        exclude_set = set(stats.get("recent_symbols", [])[:cooldown_n])
        if settings.get("unique_coin_daily", True):
            exclude_set.update(stats.get("published_today_symbols", []))
        if is_dry_run:
            exclude_set.update(stats.get("recent_dry_run_symbols", [])[:15])
        recent_syms = list(exclude_set)

        chart_path: Optional[Path] = None
        sources_used: List[str] = ["Binance Spot 15m"]
        if sources_cfg.get("tradingview_15m", True):
            sources_used.append("TradingView 15m")
        if sources_cfg.get("coinmarketcap", True):
            sources_used.append("CoinMarketCap")
        if sources_cfg.get("moneycontrol", True):
            sources_used.append("Moneycontrol")
        if sources_cfg.get("binance_square_trends", True):
            sources_used.append("Binance Square Trends")

        if post_type == "spot_signal":
            if not chosen_idea:
                chosen_idea = db.get_next_queued_idea(prefer_high_only=True)
                if chosen_idea and chosen_idea.get("coin_symbol") and not preferred_symbol:
                    preferred_symbol = chosen_idea["coin_symbol"]

            setups = market_research.scan_top_spot_setups(
                exclude_symbols=recent_syms,
                preferred_symbol=preferred_symbol,
                limit=6,
            )
            if not setups:
                setups = market_research.scan_top_spot_setups(exclude_symbols=[], preferred_symbol=preferred_symbol, limit=4)
            if not setups:
                raise RuntimeError("No valid Binance Spot USDT setups returned from market scanner.")

            top_setup = setups[0]
            active_symbol = top_setup["symbol"]
            composed = ai_research.compose_spot_signal_post(top_setup, news_context, settings, idea_context=chosen_idea)
            levels = composed["levels"]

            if settings.get("attach_chart", True):
                chart_path = chart_generator.generate_15m_chart(
                    df=top_setup["df"],
                    symbol=top_setup["symbol"],
                    live_price=top_setup["live_price"],
                    tick_size=top_setup.get("tick_size"),
                    levels=levels,
                    post_type="spot_signal",
                    tv_rating=top_setup.get("tv_rating_label", ""),
                )

            pub_res = sq_client.publish_post(
                api_key=api_key,
                body_text=composed["body_text"],
                coin_symbol=top_setup["symbol"],
                image_paths=[chart_path] if chart_path else None,
                dry_run=is_dry_run,
            )

            post_row = {
                "post_type": "spot_signal",
                "symbol": top_setup["symbol"],
                "pair": top_setup["pair"],
                "current_price": top_setup["live_price"],
                "buy_low": levels["buy_low"],
                "buy_high": levels["buy_high"],
                "target_1": levels["target_1"],
                "target_2": levels["target_2"],
                "target_3": levels["target_3"],
                "stop_loss": levels["stop_loss"],
                "title": f"${top_setup['symbol']} Spot 15m Setup",
                "body_text": pub_res["body_text"],
                "chart_filename": chart_path.name if chart_path else None,
                "uploaded_image_url": pub_res.get("uploaded_image_url"),
                "square_post_id": pub_res.get("id"),
                "square_post_url": pub_res.get("shareLink"),
                "status": pub_res["status"],
                "sources_used": sources_used,
                "ai_models_used": composed["ai_models_used"],
                "research_summary": composed["research_summary"],
                "idea_id": chosen_idea["id"] if chosen_idea else None,
            }
        else:
            # Market insight / User idea / Creator inspiration post (~20% slice)
            if not chosen_idea:
                chosen_idea = db.get_next_queued_idea(prefer_high_only=False)
            if not chosen_idea and news_context:
                # Pick a fresh internet headline preferring a coin not posted recently
                used_insight_coins = set(stats.get("recent_insight_symbols", [])[:10])
                if settings.get("unique_coin_daily", True):
                    used_insight_coins.update(stats.get("published_today_symbols", []))
                picked = next(
                    (
                        item for item in news_context
                        if (item.get("coin_symbol") or "").upper().lstrip("$") not in used_insight_coins
                    ),
                    news_context[0],
                )
                new_id = db.add_idea(
                    topic=picked["topic"],
                    source=picked["source"],
                    coin_symbol=picked.get("coin_symbol", "BTC"),
                    notes=picked.get("notes", ""),
                    post_mode="insight",
                    source_url=picked.get("source_url", ""),
                    priority="normal",
                )
                chosen_idea = {
                    "id": new_id,
                    "source": picked["source"],
                    "topic": picked["topic"],
                    "coin_symbol": picked.get("coin_symbol", "BTC"),
                    "notes": picked.get("notes", ""),
                }

            if not chosen_idea:
                chosen_idea = {
                    "id": None,
                    "source": "market_radar",
                    "topic": "Top Liquid Spot Cryptocurrencies 15m Momentum Watch",
                    "coin_symbol": preferred_symbol or "BTC",
                    "notes": "Cross-market spot structure across BTC, ETH, SOL and major alts.",
                }

            coin_sym = (preferred_symbol or chosen_idea.get("coin_symbol") or "BTC").upper().lstrip("$")
            active_symbol = coin_sym
            snapshot = market_research.scan_top_spot_setups(exclude_symbols=[], preferred_symbol=coin_sym, limit=5)
            composed = ai_research.compose_insight_post(chosen_idea, snapshot, news_context, settings)

            matching_setup = next((s for s in snapshot if s["symbol"] == composed["symbol"]), snapshot[0] if snapshot else None)
            if settings.get("attach_chart", True) and matching_setup is not None:
                chart_path = chart_generator.generate_15m_chart(
                    df=matching_setup["df"],
                    symbol=matching_setup["symbol"],
                    live_price=matching_setup["live_price"],
                    tick_size=matching_setup.get("tick_size"),
                    levels=None,
                    post_type="market_insight",
                    tv_rating=matching_setup.get("tv_rating_label", ""),
                )

            pub_res = sq_client.publish_post(
                api_key=api_key,
                body_text=composed["body_text"],
                coin_symbol=composed["symbol"],
                image_paths=[chart_path] if chart_path else None,
                dry_run=is_dry_run,
            )

            row_type = "user_idea" if chosen_idea.get("source") == "user" else "market_insight"
            post_row = {
                "post_type": row_type,
                "symbol": composed["symbol"],
                "pair": composed["pair"],
                "current_price": matching_setup["live_price"] if matching_setup else None,
                "buy_low": None,
                "buy_high": None,
                "target_1": None,
                "target_2": None,
                "target_3": None,
                "stop_loss": None,
                "title": chosen_idea.get("topic", "Market Insight")[:120],
                "body_text": pub_res["body_text"],
                "chart_filename": chart_path.name if chart_path else None,
                "uploaded_image_url": pub_res.get("uploaded_image_url"),
                "square_post_id": pub_res.get("id"),
                "square_post_url": pub_res.get("shareLink"),
                "status": pub_res["status"],
                "sources_used": sources_used,
                "ai_models_used": composed["ai_models_used"],
                "research_summary": composed["research_summary"],
                "idea_id": chosen_idea.get("id"),
            }

        saved_id = db.record_post(post_row)
        if chosen_idea and chosen_idea.get("id") and not is_dry_run:
            db.mark_idea_status(chosen_idea["id"], "used", post_id=saved_id)

        now_iso = datetime.now(timezone.utc).isoformat()
        db.set_state("last_run_at", now_iso)
        db.set_state("last_error", "")
        if db.get_state("automation_running") == "true":
            db.set_state("next_run_at", _compute_next_run_iso(int(settings.get("interval_minutes", 15))))

        db.log_activity(
            "SUCCESS",
            trigger_source,
            f"[{pub_res['status'].upper()}] Posted ${post_row['symbol']} ({post_row['post_type']}) — ID={post_row['square_post_id'] or 'preview'}",
        )
        post_row["id"] = saved_id
        return {"ok": True, "post": post_row}

    except Exception as exc:
        err_text = str(exc)
        db.set_state("last_error", err_text)
        db.log_activity("ERROR", trigger_source, f"Cycle failed: {err_text}")
        try:
            db.record_post({
                "post_type": active_post_type,
                "symbol": active_symbol,
                "pair": "",
                "title": "Failed Post Attempt",
                "body_text": f"Error: {err_text}",
                "status": "failed",
                "error_message": err_text,
                "sources_used": [],
                "ai_models_used": [],
                "research_summary": err_text,
            })
        except Exception:
            pass
        return {"ok": False, "error": err_text}
    finally:
        _run_lock.release()


def _scheduled_tick() -> None:
    """APScheduler job entrypoint — runs only when automation_running is true."""
    if db.get_state("automation_running") != "true":
        return
    run_single_cycle(trigger_source="scheduler_15m")


def init_scheduler() -> BackgroundScheduler:
    """Initialize APScheduler and restore running state if persisted as active."""
    global _scheduler
    if _scheduler is None:
        _scheduler = BackgroundScheduler(timezone="UTC")
        _scheduler.start()

    if db.get_state("automation_running") == "true":
        settings = config.load_settings()
        _schedule_job(int(settings.get("interval_minutes", 15)))
    return _scheduler


def _schedule_job(interval_minutes: int) -> None:
    if _scheduler is None:
        init_scheduler()
    if _scheduler.get_job(JOB_ID):
        _scheduler.remove_job(JOB_ID)
    _scheduler.add_job(
        _scheduled_tick,
        trigger="interval",
        minutes=interval_minutes,
        id=JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    db.set_state("next_run_at", _compute_next_run_iso(interval_minutes))


def start_automation(run_immediately: bool = False) -> Dict[str, Any]:
    """Start the 15-minute Binance Square automation."""
    settings = config.load_settings()
    interval = int(settings.get("interval_minutes", 15))
    db.set_state("automation_running", "true")
    _schedule_job(interval)
    db.log_activity("INFO", "control", f"Automation STARTED (every {interval} min, max {settings['daily_target_posts']}/day).")

    immediate_result = None
    if run_immediately:
        immediate_result = run_single_cycle(trigger_source="start_now")
    return {"running": True, "interval_minutes": interval, "immediate_result": immediate_result}


def stop_automation() -> Dict[str, Any]:
    """Stop/pause the 15-minute Binance Square automation immediately."""
    db.set_state("automation_running", "false")
    db.set_state("next_run_at", "")
    if _scheduler and _scheduler.get_job(JOB_ID):
        _scheduler.remove_job(JOB_ID)
    db.log_activity("INFO", "control", "Automation STOPPED by user.")
    return {"running": False}


def refresh_schedule_if_running() -> None:
    if db.get_state("automation_running") == "true":
        settings = config.load_settings()
        _schedule_job(int(settings.get("interval_minutes", 15)))


def enrich_posts_with_live_tracking(posts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Compare Spot Signal levels against current live Binance Spot price."""
    symbols = list({p["symbol"] for p in posts if p.get("post_type") == "spot_signal" and p.get("symbol")})
    try:
        live_prices = market_research.get_live_spot_prices(symbols)
    except Exception:
        live_prices = {}

    enriched = []
    for p in posts:
        item = dict(p)
        cur = live_prices.get(item.get("symbol", ""))
        item["live_market_price"] = cur
        item["signal_status"] = ""
        item["pnl_pct"] = None
        if cur and item.get("post_type") == "spot_signal" and item.get("buy_high"):
            mid_entry = ((item.get("buy_low") or cur) + item["buy_high"]) / 2.0
            pnl = round(((cur - mid_entry) / mid_entry) * 100, 2)
            item["pnl_pct"] = pnl
            if item.get("target_3") and cur >= item["target_3"]:
                item["signal_status"] = "TP3 Hit"
            elif item.get("target_2") and cur >= item["target_2"]:
                item["signal_status"] = "TP2 Hit"
            elif item.get("target_1") and cur >= item["target_1"]:
                item["signal_status"] = "TP1 Hit"
            elif item.get("stop_loss") and cur <= item["stop_loss"]:
                item["signal_status"] = "SL Hit"
            elif (item.get("buy_low") or 0) <= cur <= item["buy_high"]:
                item["signal_status"] = "In Buy Zone"
            elif cur < (item.get("buy_low") or 0):
                item["signal_status"] = "Below Entry"
            else:
                item["signal_status"] = "Running"
        enriched.append(item)
    return enriched
