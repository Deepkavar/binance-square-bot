"""Flask web server & REST API for the Binance Square 15m Spot Automation Dashboard."""

import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict

from flask import Flask, jsonify, redirect, render_template, request, send_from_directory, session, url_for

import ai_research
import automation_engine
import config
import database as db
import market_research

BASE_DIR = Path(__file__).resolve().parent
app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static"),
)


def _load_secret_key() -> str:
    env_secret = os.environ.get("FLASK_SECRET_KEY", "").strip()
    if env_secret:
        return env_secret
    secret_file = config.DATA_DIR / ".secret_key"
    if secret_file.exists():
        return secret_file.read_text(encoding="utf-8").strip()
    generated = secrets.token_hex(32)
    secret_file.write_text(generated, encoding="utf-8")
    return generated


app.secret_key = _load_secret_key()
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=14)
_app_initialized = False


def init_app() -> None:
    """Initialize SQLite DB and APScheduler exactly once (safe for Gunicorn single worker)."""
    global _app_initialized
    if _app_initialized:
        return
    db.init_db()
    automation_engine.init_scheduler()
    _app_initialized = True


def _dashboard_password() -> str:
    return os.environ.get("DASHBOARD_PASSWORD", "").strip()


@app.before_request
def _require_auth():
    pw = _dashboard_password()
    if not pw:
        return None
    if request.endpoint in ("login", "logout", "health", "static"):
        return None
    if session.get("authenticated") is True:
        return None
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    return redirect(url_for("login"))


@app.route("/health", methods=["GET"])
def health():
    init_app()
    return jsonify({"ok": True, "running": db.get_state("automation_running") == "true"})


@app.route("/login", methods=["GET", "POST"])
def login():
    pw = _dashboard_password()
    if not pw:
        return redirect(url_for("index"))
    error = ""
    if request.method == "POST":
        supplied = request.form.get("password", "")
        if hmac.compare_digest(supplied, pw):
            session.permanent = True
            session["authenticated"] = True
            return redirect(url_for("index"))
        error = "Incorrect dashboard password."
    return render_template("login.html", error=error)


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


def _utc_reset_seconds() -> int:
    now = datetime.now(timezone.utc)
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int((tomorrow - now).total_seconds())


@app.route("/")
def index():
    return render_template("index.html", auth_enabled=bool(_dashboard_password()))


@app.route("/charts/<path:filename>")
def serve_chart(filename: str):
    return send_from_directory(str(config.CHARTS_DIR), filename)


@app.route("/api/status", methods=["GET"])
def api_status():
    settings = config.load_settings()
    stats = db.get_daily_stats()
    hard_limit = int(settings.get("daily_hard_limit", 100))
    target_limit = min(hard_limit, int(settings.get("daily_target_posts", 96)))
    used = stats["published_today"]

    return jsonify({
        "running": db.get_state("automation_running") == "true",
        "next_run_at": db.get_state("next_run_at"),
        "last_run_at": db.get_state("last_run_at"),
        "last_error": db.get_state("last_error"),
        "server_time_utc": datetime.now(timezone.utc).isoformat(),
        "utc_reset_seconds": _utc_reset_seconds(),
        "quota": {
            "published_today": used,
            "daily_target_posts": target_limit,
            "daily_hard_limit": hard_limit,
            "remaining_out_of_100": max(0, hard_limit - used),
            "remaining_out_of_target": max(0, target_limit - used),
            "uploads_today": stats["uploads_today"],
            "upload_hard_limit": int(settings.get("daily_upload_limit", 400)),
            "spot_signals_today": stats["spot_signals_today"],
            "insights_today": stats["insights_today"],
            "spot_ratio_pct": stats["spot_ratio_pct"],
            "target_spot_ratio_pct": round(float(settings.get("spot_signal_ratio", 0.80)) * 100),
            "dry_runs_today": stats["dry_runs_today"],
            "failed_today": stats["failed_today"],
        },
        "settings": config.get_public_settings(settings),
    })


@app.route("/api/automation/start", methods=["POST"])
def api_start_automation():
    body = request.get_json(force=True, silent=True) or {}
    run_now = bool(body.get("run_immediately", False))
    res = automation_engine.start_automation(run_immediately=run_now)
    return jsonify({"ok": True, **res})


@app.route("/api/automation/stop", methods=["POST"])
def api_stop_automation():
    res = automation_engine.stop_automation()
    return jsonify({"ok": True, **res})


@app.route("/api/post/trigger", methods=["POST"])
def api_trigger_post():
    body = request.get_json(force=True, silent=True) or {}
    dry_run = body.get("dry_run")
    if dry_run is not None:
        dry_run = bool(dry_run)
    res = automation_engine.run_single_cycle(
        force_type=body.get("force_type") or None,
        preferred_symbol=body.get("coin_symbol") or None,
        idea_id=body.get("idea_id"),
        dry_run_override=dry_run,
        trigger_source="dashboard_manual",
    )
    status_code = 200 if res.get("ok") else 400
    return jsonify(res), status_code


@app.route("/api/posts", methods=["GET"])
def api_posts():
    limit = min(200, int(request.args.get("limit", 60)))
    status_filter = request.args.get("status", "all")
    post_type = request.args.get("type", "all")
    with_live = request.args.get("live", "1") == "1"

    posts = db.get_posts(limit=limit, status_filter=status_filter, post_type=post_type)
    if with_live and posts:
        posts = automation_engine.enrich_posts_with_live_tracking(posts)
    return jsonify({"posts": posts})


@app.route("/api/ideas", methods=["GET"])
def api_get_ideas():
    status = request.args.get("status", "all")
    return jsonify({"ideas": db.get_ideas(status=status, limit=100)})


@app.route("/api/ideas", methods=["POST"])
def api_create_idea():
    body = request.get_json(force=True, silent=True) or {}
    topic = (body.get("topic") or "").strip()
    if not topic:
        return jsonify({"ok": False, "error": "Idea topic is required."}), 400

    idea_id = db.add_idea(
        topic=topic,
        source=body.get("source", "user"),
        coin_symbol=body.get("coin_symbol", ""),
        notes=body.get("notes", ""),
        post_mode=body.get("post_mode", "auto"),
        source_url=body.get("source_url", ""),
        priority=body.get("priority", "normal"),
    )
    db.log_activity("INFO", "ideas", f"Queued idea #{idea_id}: {topic[:90]}")
    return jsonify({"ok": True, "id": idea_id})


@app.route("/api/ideas/<int:idea_id>", methods=["DELETE"])
def api_delete_idea(idea_id: int):
    db.delete_idea(idea_id)
    return jsonify({"ok": True})


@app.route("/api/ideas/<int:idea_id>/priority", methods=["POST"])
def api_prioritize_idea(idea_id: int):
    body = request.get_json(force=True, silent=True) or {}
    prio = "high" if body.get("priority") == "high" else "normal"
    with db.get_conn() as conn:
        conn.execute("UPDATE ideas SET priority = ? WHERE id = ?", (prio, idea_id))
    return jsonify({"ok": True})


@app.route("/api/ideas/discover", methods=["GET"])
def api_discover_ideas():
    settings = config.load_settings()
    ideas = market_research.discover_internet_ideas(settings.get("research_sources"))
    return jsonify({"ideas": ideas, "count": len(ideas)})


@app.route("/api/market/scan", methods=["GET"])
def api_market_scan():
    symbol = request.args.get("symbol") or None
    limit = min(14, int(request.args.get("limit", 8)))
    setups = market_research.scan_top_spot_setups(exclude_symbols=[], preferred_symbol=symbol, limit=limit)
    # Strip DataFrame before JSON serialization
    cleaned = []
    for s in setups:
        item = {k: v for k, v in s.items() if k != "df"}
        cleaned.append(item)
    return jsonify({"setups": cleaned})


@app.route("/api/settings", methods=["POST"])
def api_update_settings():
    body = request.get_json(force=True, silent=True) or {}
    current = config.load_settings()
    prev_interval = int(current.get("interval_minutes", 15))

    if "binance_square_api_key" in body and body["binance_square_api_key"].strip():
        current["binance_square_api_key"] = body["binance_square_api_key"].strip()

    for field in [
        "interval_minutes",
        "daily_target_posts",
        "spot_signal_ratio",
        "attach_chart",
        "dry_run_mode",
        "unique_coin_daily",
        "coin_cooldown_posts",
        "ai_consensus_mode",
    ]:
        if field in body:
            current[field] = body[field]

    if "research_sources" in body and isinstance(body["research_sources"], dict):
        current["research_sources"].update(body["research_sources"])

    if "ai_providers" in body and isinstance(body["ai_providers"], dict):
        for prov, pdata in body["ai_providers"].items():
            if prov not in current["ai_providers"] or not isinstance(pdata, dict):
                continue
            if "enabled" in pdata:
                current["ai_providers"][prov]["enabled"] = bool(pdata["enabled"])
            if "model" in pdata and str(pdata["model"]).strip():
                current["ai_providers"][prov]["model"] = str(pdata["model"]).strip()
            if "api_key" in pdata and str(pdata["api_key"]).strip():
                current["ai_providers"][prov]["api_key"] = str(pdata["api_key"]).strip()

    saved = config.save_settings(current)
    if int(saved.get("interval_minutes", 15)) != prev_interval:
        automation_engine.refresh_schedule_if_running()
    db.log_activity("INFO", "settings", "Updated automation & AI settings.")
    return jsonify({"ok": True, "settings": config.get_public_settings(saved)})


@app.route("/api/ai/test", methods=["POST"])
def api_test_ai_provider():
    body = request.get_json(force=True, silent=True) or {}
    provider = body.get("provider", "")
    settings = config.load_settings()
    prov_cfg = dict(settings.get("ai_providers", {}).get(provider, {}))
    if body.get("api_key"):
        prov_cfg["api_key"] = body["api_key"]
    if body.get("model"):
        prov_cfg["model"] = body["model"]

    try:
        label, txt = ai_research.query_provider(provider, prov_cfg, "Reply with exactly: OK - Spot analyst ready.")
        return jsonify({"ok": True, "label": label, "reply": txt[:120]})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.route("/api/logs", methods=["GET"])
def api_logs():
    return jsonify({"logs": db.get_logs(limit=100)})


def main() -> None:
    init_app()
    host = os.environ.get("DASHBOARD_HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", os.environ.get("DASHBOARD_PORT", "5055")))
    db.log_activity("INFO", "server", f"Dashboard started at http://{host}:{port}")
    app.run(host=host, port=port, debug=False, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
