"""SQLite persistence layer for posts, daily quotas, ideas queue, and logs."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from config import DB_PATH


@contextmanager
def get_conn():
    conn = sqlite3.connect(str(DB_PATH), timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    """Create database tables if missing and seed initial state."""
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS bot_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                date_utc TEXT NOT NULL,
                post_type TEXT NOT NULL,
                symbol TEXT NOT NULL,
                pair TEXT,
                current_price REAL,
                buy_low REAL,
                buy_high REAL,
                target_1 REAL,
                target_2 REAL,
                target_3 REAL,
                stop_loss REAL,
                title TEXT,
                body_text TEXT NOT NULL,
                chart_filename TEXT,
                uploaded_image_url TEXT,
                square_post_id TEXT,
                square_post_url TEXT,
                status TEXT NOT NULL,
                error_message TEXT,
                sources_used TEXT,
                ai_models_used TEXT,
                research_summary TEXT,
                idea_id INTEGER
            );

            CREATE INDEX IF NOT EXISTS idx_posts_date_utc ON posts(date_utc);
            CREATE INDEX IF NOT EXISTS idx_posts_status ON posts(status);

            CREATE TABLE IF NOT EXISTS ideas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                source TEXT NOT NULL,
                topic TEXT NOT NULL,
                coin_symbol TEXT,
                notes TEXT,
                post_mode TEXT NOT NULL DEFAULT 'auto',
                source_url TEXT,
                priority TEXT NOT NULL DEFAULT 'normal',
                status TEXT NOT NULL DEFAULT 'queued',
                used_post_id INTEGER
            );

            CREATE INDEX IF NOT EXISTS idx_ideas_status ON ideas(status);

            CREATE TABLE IF NOT EXISTS activity_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                level TEXT NOT NULL,
                category TEXT NOT NULL,
                message TEXT NOT NULL
            );
            """
        )
        now_iso = datetime.now(timezone.utc).isoformat()
        defaults = {
            "automation_running": "false",
            "next_run_at": "",
            "last_run_at": "",
            "last_error": "",
        }
        for k, v in defaults.items():
            conn.execute(
                "INSERT OR IGNORE INTO bot_state (key, value, updated_at) VALUES (?, ?, ?)",
                (k, v, now_iso),
            )


def get_state(key: str, default: str = "") -> str:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM bot_state WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default


def set_state(key: str, value: str) -> None:
    now_iso = datetime.now(timezone.utc).isoformat()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO bot_state (key, value, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (key, value, now_iso),
        )


def log_activity(level: str, category: str, message: str) -> None:
    now_iso = datetime.now(timezone.utc).isoformat()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO activity_logs (timestamp, level, category, message) VALUES (?, ?, ?, ?)",
            (now_iso, level.upper(), category, message),
        )
        # Retain latest 600 log entries
        conn.execute(
            "DELETE FROM activity_logs WHERE id NOT IN (SELECT id FROM activity_logs ORDER BY id DESC LIMIT 600)"
        )


def get_logs(limit: int = 80) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM activity_logs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


def record_post(data: Dict[str, Any]) -> int:
    now = datetime.now(timezone.utc)
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO posts (
                created_at, date_utc, post_type, symbol, pair,
                current_price, buy_low, buy_high, target_1, target_2, target_3, stop_loss,
                title, body_text, chart_filename, uploaded_image_url,
                square_post_id, square_post_url, status, error_message,
                sources_used, ai_models_used, research_summary, idea_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data.get("created_at", now.isoformat()),
                data.get("date_utc", now.strftime("%Y-%m-%d")),
                data["post_type"],
                data["symbol"],
                data.get("pair"),
                data.get("current_price"),
                data.get("buy_low"),
                data.get("buy_high"),
                data.get("target_1"),
                data.get("target_2"),
                data.get("target_3"),
                data.get("stop_loss"),
                data.get("title"),
                data["body_text"],
                data.get("chart_filename"),
                data.get("uploaded_image_url"),
                data.get("square_post_id"),
                data.get("square_post_url"),
                data["status"],
                data.get("error_message"),
                json.dumps(data.get("sources_used", [])),
                json.dumps(data.get("ai_models_used", [])),
                data.get("research_summary", ""),
                data.get("idea_id"),
            ),
        )
        return cur.lastrowid


def get_posts(limit: int = 100, status_filter: Optional[str] = None, post_type: Optional[str] = None) -> List[Dict[str, Any]]:
    query = "SELECT * FROM posts WHERE 1=1"
    params: List[Any] = []
    if status_filter and status_filter != "all":
        query += " AND status = ?"
        params.append(status_filter)
    if post_type and post_type != "all":
        query += " AND post_type = ?"
        params.append(post_type)
    query += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["sources_used"] = json.loads(item["sources_used"] or "[]")
            item["ai_models_used"] = json.loads(item["ai_models_used"] or "[]")
            out.append(item)
        return out


def get_daily_stats(date_utc: Optional[str] = None) -> Dict[str, Any]:
    day = date_utc or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT post_type, status, chart_filename, uploaded_image_url
            FROM posts
            WHERE date_utc = ? AND status IN ('published', 'success_without_post_id')
            """,
            (day,),
        ).fetchall()

        published_total = len(rows)
        spot_count = sum(1 for r in rows if r["post_type"] == "spot_signal")
        insight_count = published_total - spot_count
        uploads_count = sum(1 for r in rows if r["uploaded_image_url"])

        recent_symbols_rows = conn.execute(
            """
            SELECT symbol FROM posts
            WHERE post_type = 'spot_signal' AND status IN ('published', 'success_without_post_id')
            ORDER BY id DESC LIMIT 120
            """
        ).fetchall()
        recent_symbols = [r["symbol"] for r in recent_symbols_rows]

        today_published_rows = conn.execute(
            """
            SELECT DISTINCT symbol FROM posts
            WHERE date_utc = ? AND status IN ('published', 'success_without_post_id')
            """,
            (day,),
        ).fetchall()
        published_today_symbols = [r["symbol"] for r in today_published_rows]

        dry_run_sym_rows = conn.execute(
            """
            SELECT symbol FROM posts
            WHERE status = 'dry_run'
            ORDER BY id DESC LIMIT 20
            """
        ).fetchall()
        recent_dry_run_symbols = [r["symbol"] for r in dry_run_sym_rows]

        insight_sym_rows = conn.execute(
            """
            SELECT symbol FROM posts
            WHERE post_type != 'spot_signal' AND status IN ('published', 'success_without_post_id')
            ORDER BY id DESC LIMIT 20
            """
        ).fetchall()
        recent_insight_symbols = [r["symbol"] for r in insight_sym_rows]

        dry_run_today = conn.execute(
            "SELECT COUNT(*) AS c FROM posts WHERE date_utc = ? AND status = 'dry_run'", (day,)
        ).fetchone()["c"]

        failed_today = conn.execute(
            "SELECT COUNT(*) AS c FROM posts WHERE date_utc = ? AND status = 'failed'", (day,)
        ).fetchone()["c"]

    spot_pct = round((spot_count / published_total) * 100, 1) if published_total > 0 else 80.0
    return {
        "date_utc": day,
        "published_today": published_total,
        "spot_signals_today": spot_count,
        "insights_today": insight_count,
        "spot_ratio_pct": spot_pct,
        "uploads_today": uploads_count,
        "dry_runs_today": dry_run_today,
        "failed_today": failed_today,
        "recent_symbols": recent_symbols,
        "published_today_symbols": published_today_symbols,
        "recent_dry_run_symbols": recent_dry_run_symbols,
        "recent_insight_symbols": recent_insight_symbols,
    }


def add_idea(
    topic: str,
    source: str = "user",
    coin_symbol: str = "",
    notes: str = "",
    post_mode: str = "auto",
    source_url: str = "",
    priority: str = "normal",
) -> int:
    now_iso = datetime.now(timezone.utc).isoformat()
    clean_coin = coin_symbol.strip().upper().lstrip("$")
    with get_conn() as conn:
        # Deduplicate identical queued topics
        existing = conn.execute(
            "SELECT id FROM ideas WHERE LOWER(topic) = LOWER(?) AND status = 'queued'",
            (topic.strip(),),
        ).fetchone()
        if existing:
            return existing["id"]
        cur = conn.execute(
            """
            INSERT INTO ideas (created_at, source, topic, coin_symbol, notes, post_mode, source_url, priority, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'queued')
            """,
            (
                now_iso,
                source,
                topic.strip(),
                clean_coin,
                notes.strip(),
                post_mode,
                source_url.strip(),
                priority,
            ),
        )
        return cur.lastrowid


def get_ideas(status: Optional[str] = None, limit: int = 80) -> List[Dict[str, Any]]:
    query = "SELECT * FROM ideas"
    params: List[Any] = []
    if status and status != "all":
        query += " WHERE status = ?"
        params.append(status)
    query += " ORDER BY CASE WHEN priority = 'high' THEN 0 ELSE 1 END, id DESC LIMIT ?"
    params.append(limit)
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(query, params).fetchall()]


def get_next_queued_idea(prefer_high_only: bool = False) -> Optional[Dict[str, Any]]:
    query = "SELECT * FROM ideas WHERE status = 'queued'"
    if prefer_high_only:
        query += " AND priority = 'high'"
    query += " ORDER BY CASE WHEN priority = 'high' THEN 0 ELSE 1 END, id ASC LIMIT 1"
    with get_conn() as conn:
        row = conn.execute(query).fetchone()
        return dict(row) if row else None


def mark_idea_status(idea_id: int, status: str, post_id: Optional[int] = None) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE ideas SET status = ?, used_post_id = COALESCE(?, used_post_id) WHERE id = ?",
            (status, post_id, idea_id),
        )


def delete_idea(idea_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM ideas WHERE id = ?", (idea_id,))
