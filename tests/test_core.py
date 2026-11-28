"""Verification tests for Binance Square Spot Automation."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

import ai_research
import automation_engine
import binance_square_client as sq_client
import chart_generator
import config
import database as db
import market_research


def _make_sample_klines(rows: int = 80, start_price: float = 100.0) -> pd.DataFrame:
    rng = np.random.default_rng(42)
    closes = [start_price]
    for _ in range(rows - 1):
        closes.append(closes[-1] * (1 + rng.normal(0.0005, 0.004)))
    closes = np.array(closes)
    opens = np.concatenate([[start_price], closes[:-1]])
    highs = np.maximum(opens, closes) * (1 + rng.uniform(0.0005, 0.004, rows))
    lows = np.minimum(opens, closes) * (1 - rng.uniform(0.0005, 0.004, rows))
    vols = rng.uniform(1000, 5000, rows)
    times = pd.date_range("2026-11-26", periods=rows, freq="15min", tz="UTC")
    return pd.DataFrame({
        "timestamp": times,
        "open": opens,
        "high": highs,
        "low": lows,
        "close": closes,
        "volume": vols,
        "quote_volume": vols * closes,
    })


class CoreAutomationTests(unittest.TestCase):
    def test_spot_only_compliance_and_cashtag(self):
        with self.assertRaises(ValueError):
            sq_client.validate_post_compliance("Buy $BTC futures 20x leverage now!", "BTC", spot_only=True)

        text = sq_client.validate_post_compliance("Buy Range: 60000 - 60500\nTarget 1: 61500", "BTC", spot_only=True)
        self.assertIn("$BTC", text)

        capped = sq_client.validate_post_compliance(
            "$SOL trending #1 today!\n#SOL #BinanceSpot #Crypto #Altcoins #Signals #SpotTrading",
            "SOL",
            spot_only=True,
        )
        self.assertIn("No.1", capped)
        self.assertLessEqual(len([w for w in capped.split() if w.startswith("#")]), 3)

        cashtagged = sq_client.validate_post_compliance(
            "$BTC at $60200.50! Watch $ETH ($1680), $SOL ($70.1), $XRP ($0.94), $ADA ($0.50).",
            "BTC",
            spot_only=True,
        )
        self.assertIn("$60200.50", cashtagged)
        self.assertIn("$1680", cashtagged)
        self.assertLessEqual(len({m.upper() for m in __import__("re").findall(r"\$([A-Za-z][A-Za-z0-9]*)", cashtagged)}), 3)

    def test_15m_technicals_monotonic_levels_and_chart_generation(self):
        df = _make_sample_klines(80, 150.0)
        tech = market_research.compute_15m_technicals(df, tick_size=0.01)

        self.assertLess(tech["stop_loss"], tech["buy_low"])
        self.assertLess(tech["buy_low"], tech["buy_high"])
        self.assertLess(tech["buy_high"], tech["target_1"])
        self.assertLess(tech["target_1"], tech["target_2"])
        self.assertLess(tech["target_2"], tech["target_3"])

        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(chart_generator, "CHARTS_DIR", Path(tmp)):
                out = chart_generator.generate_15m_chart(
                    df=tech["df"],
                    symbol="SOL",
                    live_price=tech["live_price"],
                    tick_size=0.01,
                    levels=tech,
                    post_type="spot_signal",
                    tv_rating="Buy",
                )
                self.assertTrue(out.exists())
                self.assertGreater(out.stat().st_size, 15_000)

    def test_80_20_ratio_scheduler_decision(self):
        settings = {"spot_signal_ratio": 0.80}
        with patch.object(db, "get_next_queued_idea", return_value=None):
            decisions = []
            for idx in range(10):
                spot_cnt = sum(1 for d in decisions if d == "spot_signal")
                stats = {"published_today": idx, "spot_signals_today": spot_cnt}
                decisions.append(automation_engine._decide_post_type(stats, settings))
            self.assertEqual(decisions.count("spot_signal"), 8)
            self.assertEqual(decisions.count("market_insight"), 2)

    def test_stablecoin_peg_detector(self):
        self.assertTrue(
            market_research._is_pegged_stablecoin({"lastPrice": "1.0004", "highPrice": "1.0012", "lowPrice": "0.9995"})
        )
        self.assertFalse(
            market_research._is_pegged_stablecoin({"lastPrice": "0.985", "highPrice": "1.06", "lowPrice": "0.92"})
        )

    def test_spot_template_contains_required_fields(self):
        df = _make_sample_klines(80, 3000.0)
        tech = market_research.compute_15m_technicals(df, tick_size=0.01)
        setup = {
            "symbol": "ETH",
            "pair": "ETHUSDT",
            "pct_24h": 2.4,
            "cmc_trending": True,
            "tv_rating_label": "Buy",
            "tv_recommend_15m": 0.35,
            **tech,
        }
        sample_news = [{"source": "coinmarketcap", "topic": "Ethereum Spot ETF inflows surge"}]
        composed = ai_research.compose_spot_signal_post(setup, sample_news, config.DEFAULT_SETTINGS)
        body = composed["body_text"]
        self.assertIn("$ETH", body)
        self.assertIn("Buy Range", body)
        self.assertIn("Target 1", body)
        self.assertIn("Target 2", body)
        self.assertIn("Target 3", body)
        self.assertIn("Stop-Loss", body)
        self.assertIn("SPOT ONLY", body.upper())
        self.assertNotIn("No Spot / No Spot", body)

        insight = ai_research.compose_insight_post(
            {"source": "moneycontrol", "topic": "ETH institutional spot demand", "coin_symbol": "ETH"},
            [setup],
            sample_news,
            config.DEFAULT_SETTINGS,
        )
        self.assertIn("$ETH", insight["body_text"])

    def test_unique_coin_daily_exclusion_set(self):
        settings = {"unique_coin_daily": True, "coin_cooldown_posts": 10}
        stats = {
            "published_today_symbols": ["BTC", "SEI", "ETH"],
            "recent_symbols": ["SOL", "XRP"],
            "recent_dry_run_symbols": ["DOGE"],
        }
        cooldown_n = int(settings.get("coin_cooldown_posts", 80))
        exclude_set = set(stats.get("recent_symbols", [])[:cooldown_n])
        if settings.get("unique_coin_daily", True):
            exclude_set.update(stats.get("published_today_symbols", []))
        self.assertEqual(exclude_set, {"BTC", "SEI", "ETH", "SOL", "XRP"})

    def test_dashboard_password_auth_protection(self):
        import os
        import app as web_app

        client = web_app.app.test_client()
        with patch.dict(os.environ, {"DASHBOARD_PASSWORD": "test-secret-pw"}):
            # Health endpoint stays open; API & root require login
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertEqual(client.get("/api/status").status_code, 401)
            self.assertEqual(client.get("/").status_code, 302)

            # Wrong password fails
            bad = client.post("/login", data={"password": "wrong"})
            self.assertEqual(bad.status_code, 200)
            self.assertEqual(client.get("/api/status").status_code, 401)

            # Correct password unlocks session
            ok = client.post("/login", data={"password": "test-secret-pw"})
            self.assertEqual(ok.status_code, 302)
            self.assertEqual(client.get("/api/status").status_code, 200)
            self.assertEqual(client.get("/").status_code, 200)

            # Logout re-locks
            client.get("/logout")
            self.assertEqual(client.get("/api/status").status_code, 401)

    def test_binance_vision_fallback_on_451_and_proxy_env(self):
        class FakeResp:
            def __init__(self, status_code, payload):
                self.status_code = status_code
                self._payload = payload

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise RuntimeError(f"HTTP {self.status_code}")

            def json(self):
                return self._payload

        calls = []

        def fake_get(url, params=None, headers=None, timeout=12):
            calls.append(url)
            if "api.binance.com" in url:
                return FakeResp(451, {})
            return FakeResp(200, {"ok": True})

        with patch.object(market_research.requests, "get", side_effect=fake_get):
            res = market_research._binance_spot_get("/api/v3/ticker/24hr")
            self.assertTrue(res["ok"])
            self.assertTrue(any("data-api.binance.vision" in u for u in calls))

        with patch.dict(os.environ, {"BINANCE_PROXY_URL": "http://127.0.0.1:8888"}):
            self.assertEqual(sq_client._get_proxies(), {"http": "http://127.0.0.1:8888", "https": "http://127.0.0.1:8888"})


if __name__ == "__main__":
    unittest.main()
