"""Headless single-run entrypoint for GitHub Actions & static GitHub Pages snapshot exporter."""

import argparse
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

import automation_engine
import config
import database as db

BASE_DIR = Path(__file__).resolve().parent
CONTROL_PATH = config.DATA_DIR / "gh_control.json"
DOCS_DIR = BASE_DIR / "docs"
DOCS_CHARTS_DIR = DOCS_DIR / "charts"
DOCS_DATA_PATH = DOCS_DIR / "data.json"


def load_control() -> Dict[str, Any]:
    if CONTROL_PATH.exists():
        try:
            return json.loads(CONTROL_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    default = {"automation_running": True}
    save_control(default)
    return default


def save_control(data: Dict[str, Any]) -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    CONTROL_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _configure_ci_ai_keys() -> None:
    """Enable AI providers automatically when supplied via GitHub Secrets env vars."""
    settings = config.load_settings()
    env_map = {
        "gemini": "GEMINI_API_KEY",
        "openai": "OPENAI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "deepseek": "DEEPSEEK_API_KEY",
        "groq": "GROQ_API_KEY",
        "openrouter": "OPENROUTER_API_KEY",
    }
    changed = False
    for prov, env_name in env_map.items():
        val = (os.environ.get(env_name) or "").strip()
        if val:
            settings["ai_providers"][prov]["api_key"] = val
            settings["ai_providers"][prov]["enabled"] = True
            changed = True
    if changed:
        config.save_settings(settings)


def export_pages_snapshot() -> None:
    """Export static JSON & recent chart PNGs so GitHub Pages displays live state."""
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    DOCS_CHARTS_DIR.mkdir(parents=True, exist_ok=True)

    settings = config.load_settings()
    stats = db.get_daily_stats()
    control = load_control()
    posts = db.get_posts(limit=60)
    try:
        posts = automation_engine.enrich_posts_with_live_tracking(posts)
    except Exception:
        pass

    # Sync latest 30 chart PNGs into docs/charts/ and prune older ones
    keep_names = {p["chart_filename"] for p in posts[:30] if p.get("chart_filename")}
    for fname in keep_names:
        src = config.CHARTS_DIR / fname
        dst = DOCS_CHARTS_DIR / fname
        if src.exists() and not dst.exists():
            shutil.copy2(src, dst)
    for existing in DOCS_CHARTS_DIR.glob("*.png"):
        if existing.name not in keep_names:
            existing.unlink(missing_ok=True)

    hard_limit = int(settings.get("daily_hard_limit", 100))
    target_limit = min(hard_limit, int(settings.get("daily_target_posts", 96)))
    used = stats["published_today"]

    snapshot = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "running": bool(control.get("automation_running", True)),
        "last_run_at": db.get_state("last_run_at"),
        "last_error": db.get_state("last_error"),
        "quota": {
            "published_today": used,
            "daily_target_posts": target_limit,
            "daily_hard_limit": hard_limit,
            "remaining_out_of_100": max(0, hard_limit - used),
            "remaining_out_of_target": max(0, target_limit - used),
            "uploads_today": stats["uploads_today"],
            "spot_signals_today": stats["spot_signals_today"],
            "insights_today": stats["insights_today"],
            "spot_ratio_pct": stats["spot_ratio_pct"],
            "dry_runs_today": stats["dry_runs_today"],
            "failed_today": stats["failed_today"],
        },
        "posts": posts,
        "ideas": db.get_ideas(status="all", limit=50),
        "logs": db.get_logs(limit=40),
    }
    DOCS_DATA_PATH.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="GitHub Actions runner for Binance Square Spot Bot")
    parser.add_argument(
        "--action",
        default="run",
        choices=["run", "dry-run", "post-idea", "add-idea", "refresh", "start", "stop"],
    )
    parser.add_argument("--coin", default="")
    parser.add_argument("--force-type", default="auto", choices=["auto", "spot_signal", "market_insight"])
    parser.add_argument("--topic", default="")
    parser.add_argument("--mode", default="auto", choices=["auto", "spot_signal", "insight"])
    parser.add_argument("--priority", default="high", choices=["high", "normal"])
    parser.add_argument("--notes", default="")
    args = parser.parse_args()

    db.init_db()
    _configure_ci_ai_keys()
    control = load_control()

    if args.action == "start":
        control["automation_running"] = True
        save_control(control)
        db.set_state("automation_running", "true")
        db.log_activity("INFO", "github_actions", "Automation STARTED via GitHub Actions.")
        export_pages_snapshot()
        return 0

    if args.action == "stop":
        control["automation_running"] = False
        save_control(control)
        db.set_state("automation_running", "false")
        db.log_activity("INFO", "github_actions", "Automation STOPPED via GitHub Actions.")
        export_pages_snapshot()
        return 0

    if args.action == "refresh":
        export_pages_snapshot()
        return 0

    created_idea_id = None
    if args.action in ("add-idea", "post-idea"):
        topic = args.topic.strip()
        if not topic:
            print("No --topic provided; skipping idea.")
            return 1
        created_idea_id = db.add_idea(
            topic=topic,
            source="user",
            coin_symbol=args.coin,
            notes=args.notes,
            post_mode=args.mode,
            priority=args.priority,
        )
        db.log_activity("INFO", "github_actions", f"Queued idea #{created_idea_id}: {topic[:80]}")
        if args.action == "add-idea":
            export_pages_snapshot()
            return 0

    is_dry_run = args.action == "dry-run"
    if args.action == "run" and not control.get("automation_running", True):
        print("Automation is currently STOPPED in data/gh_control.json; skipping cycle.")
        db.set_state("automation_running", "false")
        export_pages_snapshot()
        return 0

    db.set_state("automation_running", "true" if control.get("automation_running", True) else "false")
    forced = None if args.force_type == "auto" else args.force_type
    res = automation_engine.run_single_cycle(
        force_type=forced,
        preferred_symbol=args.coin.strip() or None,
        idea_id=created_idea_id,
        dry_run_override=is_dry_run,
        trigger_source="github_actions_click",
    )
    export_pages_snapshot()
    print(json.dumps({"ok": res.get("ok"), "error": res.get("error"), "symbol": res.get("post", {}).get("symbol")}, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
