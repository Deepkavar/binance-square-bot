"""Multi-source crypto market research engine (Binance Spot 15m, TradingView, CMC, Moneycontrol, Square trends)."""

import math
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np
import pandas as pd
import requests
from bs4 import BeautifulSoup

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)
HTTP_HEADERS = {"User-Agent": USER_AGENT}

EXCLUDED_BASES: Set[str] = {
    "USDC", "FDUSD", "TUSD", "BUSD", "DAI", "USDP", "UST", "USTC",
    "EUR", "AEUR", "EURI", "EURC", "USDE", "USD1", "USDS", "BFUSD",
    "RWUSD", "XUSD", "RLUSD", "U", "USDG", "PYUSD", "USDD", "GUSD",
    "SUSD", "FRAX", "LUSD", "CRVUSD", "GHO", "USDJ", "USDY", "PAXG", "XAUT",
    "SOXLB", "MSTRB", "CRCLB", "KORUB", "SPCXB", "SNDKB", "MUB",
}
LEVERAGED_SUFFIXES = ("UP", "DOWN", "BULL", "BEAR")


def _is_pegged_stablecoin(tick: Dict[str, Any]) -> bool:
    """Detect USD-pegged stablecoins dynamically via tight 24h range near $1.00."""
    try:
        last_px = float(tick.get("lastPrice", 0))
        high_px = float(tick.get("highPrice", 0))
        low_px = float(tick.get("lowPrice", 0))
        if 0.97 <= last_px <= 1.03 and 0.97 <= low_px <= high_px <= 1.03:
            spread = (high_px - low_px) / max(last_px, 1e-9)
            if spread < 0.015:
                return True
    except Exception:
        pass
    return False

_CACHE: Dict[str, Tuple[float, Any]] = {}


def _get_cached(key: str, ttl_seconds: int):
    entry = _CACHE.get(key)
    if entry and (time.time() - entry[0]) < ttl_seconds:
        return entry[1]
    return None


def _set_cached(key: str, value: Any) -> Any:
    _CACHE[key] = (time.time(), value)
    return value


def format_price(value: float, tick_size: Optional[float] = None) -> str:
    """Format price cleanly according to tick_size or magnitude."""
    if value is None or value <= 0:
        return "0"
    if tick_size and tick_size > 0:
        decimals = max(0, min(8, int(round(-math.log10(tick_size)))))
        rounded = round(round(value / tick_size) * tick_size, decimals)
        return f"{rounded:.{decimals}f}"
    if value >= 1000:
        return f"{value:,.2f}".replace(",", "")
    if value >= 10:
        return f"{value:.3f}"
    if value >= 1:
        return f"{value:.4f}"
    if value >= 0.01:
        return f"{value:.5f}"
    return f"{value:.7f}"


def round_price(value: float, tick_size: Optional[float] = None) -> float:
    return float(format_price(value, tick_size))


def _binance_spot_get(path: str, params: Optional[Dict[str, Any]] = None, timeout: int = 12) -> Any:
    """Fetch Binance Spot public endpoint with automatic data-api.binance.vision fallback for US/cloud runners."""
    last_err: Optional[Exception] = None
    for base in ("https://api.binance.com", "https://data-api.binance.vision"):
        try:
            resp = requests.get(f"{base}{path}", params=params, headers=HTTP_HEADERS, timeout=timeout)
            if resp.status_code in (403, 451):
                last_err = RuntimeError(f"HTTP {resp.status_code} from {base}{path}")
                continue
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            last_err = exc
            continue
    raise last_err or RuntimeError(f"Failed fetching {path} from Binance Spot endpoints")


def get_spot_usdt_whitelist() -> Dict[str, Dict[str, Any]]:
    """Fetch active Binance Spot USDT pairs (strictly excluding futures-only or leveraged tokens)."""
    cached = _get_cached("spot_whitelist", 3600)
    if cached:
        return cached

    payload = _binance_spot_get("/api/v3/exchangeInfo", params={"permissions": "SPOT"}, timeout=15)

    whitelist: Dict[str, Dict[str, Any]] = {}
    for sym in payload.get("symbols", []):
        if sym.get("status") != "TRADING" or sym.get("quoteAsset") != "USDT":
            continue
        if not sym.get("isSpotTradingAllowed", True):
            continue
        base = sym.get("baseAsset", "").upper()
        if not base or base in EXCLUDED_BASES:
            continue
        if any(base.endswith(suf) and len(base) > len(suf) + 1 for suf in LEVERAGED_SUFFIXES):
            continue

        tick_size = None
        for f in sym.get("filters", []):
            if f.get("filterType") == "PRICE_FILTER":
                try:
                    tick_size = float(f.get("tickSize", 0))
                except Exception:
                    tick_size = None
                break

        whitelist[sym["symbol"]] = {
            "pair": sym["symbol"],
            "base": base,
            "tick_size": tick_size,
        }
    return _set_cached("spot_whitelist", whitelist)


def fetch_binance_24h_tickers() -> Dict[str, Dict[str, Any]]:
    """Fetch all Binance 24h Spot ticker stats keyed by symbol."""
    cached = _get_cached("binance_tickers", 45)
    if cached:
        return cached

    raw = _binance_spot_get("/api/v3/ticker/24hr", timeout=12)
    tickers = {item["symbol"]: item for item in raw}
    return _set_cached("binance_tickers", tickers)


def fetch_15m_klines(pair: str, limit: int = 100) -> pd.DataFrame:
    """Fetch 15-minute OHLCV candlesticks from Binance Spot."""
    raw = _binance_spot_get("/api/v3/klines", params={"symbol": pair, "interval": "15m", "limit": limit}, timeout=10)
    cols = [
        "open_time", "open", "high", "low", "close", "volume",
        "close_time", "quote_volume", "trades", "taker_buy_base", "taker_buy_quote", "ignore",
    ]
    df = pd.DataFrame(raw, columns=cols)
    for c in ["open", "high", "low", "close", "volume", "quote_volume"]:
        df[c] = df[c].astype(float)
    df["timestamp"] = pd.to_datetime(df["open_time"], unit="ms", utc=True)
    return df


def compute_15m_technicals(df: pd.DataFrame, tick_size: Optional[float] = None) -> Dict[str, Any]:
    """Calculate EMA, RSI, MACD, Bollinger Bands, ATR, swing levels, and Spot buy/target/SL."""
    close = df["close"]
    high = df["high"]
    low = df["low"]
    vol = df["volume"]

    ema9 = close.ewm(span=9, adjust=False).mean()
    ema20 = close.ewm(span=20, adjust=False).mean()
    ema50 = close.ewm(span=50, adjust=False).mean()

    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    rsi_val = float(rsi.iloc[-1]) if not np.isnan(rsi.iloc[-1]) else 50.0

    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    macd_signal = macd.ewm(span=9, adjust=False).mean()
    macd_hist = macd - macd_signal

    bb_mid = close.rolling(20).mean()
    bb_std = close.rolling(20).std()
    bb_upper = bb_mid + 2 * bb_std
    bb_lower = bb_mid - 2 * bb_std

    prev_close = close.shift(1)
    tr = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
    ).max(axis=1)
    atr14 = float(tr.rolling(14).mean().iloc[-1])

    live_price = float(close.iloc[-1])
    if np.isnan(atr14) or atr14 <= 0:
        atr14 = live_price * 0.006

    vol_avg20 = float(vol.iloc[-21:-1].mean()) if len(vol) > 21 else float(vol.mean())
    vol_recent = float(vol.iloc[-3:].mean())
    vol_ratio = round(vol_recent / vol_avg20, 2) if vol_avg20 > 0 else 1.0

    recent_window = df.iloc[-40:]
    swing_low = float(recent_window["low"].min())
    swing_high = float(recent_window["high"].max())

    # Construct disciplined 15m Spot Buy Range, T1, T2, T3, and Stop Loss
    atr_pct = max(0.004, min(0.025, atr14 / live_price))
    ema20_val = float(ema20.iloc[-1])
    ema50_val = float(ema50.iloc[-1])

    support_anchor = min(live_price, max(swing_low * 1.002, ema20_val * 0.996))
    buy_low_raw = max(live_price * (1 - 1.3 * atr_pct), (live_price * 0.55 + support_anchor * 0.45) - 0.35 * atr14)
    buy_high_raw = live_price * (1 + 0.18 * atr_pct)

    if buy_low_raw >= buy_high_raw:
        buy_low_raw = buy_high_raw * (1 - max(0.006, 0.8 * atr_pct))

    # Stop loss strictly below buy_low and near local invalidation
    risk_unit = max(buy_high_raw - buy_low_raw, live_price * atr_pct * 1.25)
    risk_unit = max(live_price * 0.011, min(live_price * 0.038, risk_unit))

    stop_loss_raw = min(buy_low_raw - 0.65 * risk_unit, max(swing_low * 0.996, buy_low_raw * 0.962))
    if stop_loss_raw >= buy_low_raw * 0.992:
        stop_loss_raw = buy_low_raw * (1 - max(0.012, atr_pct * 1.2))

    entry_mid = (buy_low_raw + buy_high_raw) / 2.0
    actual_risk = max(entry_mid - stop_loss_raw, live_price * 0.01)

    t1_raw = max(buy_high_raw * 1.01, entry_mid + 1.3 * actual_risk)
    t2_raw = max(t1_raw * 1.01, entry_mid + 2.3 * actual_risk, swing_high * 0.998 if swing_high > t1_raw else 0)
    t3_raw = max(t2_raw * 1.012, entry_mid + 3.5 * actual_risk)

    buy_low = round_price(buy_low_raw, tick_size)
    buy_high = round_price(buy_high_raw, tick_size)
    stop_loss = round_price(stop_loss_raw, tick_size)
    target_1 = round_price(t1_raw, tick_size)
    target_2 = round_price(t2_raw, tick_size)
    target_3 = round_price(t3_raw, tick_size)

    # Guarantee strict monotonic inequalities after tick rounding
    if buy_low >= buy_high:
        buy_low = round_price(buy_high * 0.992, tick_size)
    if stop_loss >= buy_low:
        stop_loss = round_price(buy_low * 0.985, tick_size)
    if target_1 <= buy_high:
        target_1 = round_price(buy_high * 1.012, tick_size)
    if target_2 <= target_1:
        target_2 = round_price(target_1 * 1.015, tick_size)
    if target_3 <= target_2:
        target_3 = round_price(target_2 * 1.018, tick_size)

    # Score setup quality for Spot 15m chart
    score = 50.0
    if live_price >= ema20_val:
        score += 10
    if ema20_val >= ema50_val:
        score += 12
    if 40 <= rsi_val <= 66:
        score += 12
    elif 30 <= rsi_val < 40:
        score += 9  # Oversold bounce zone
    elif rsi_val > 74:
        score -= 18  # Avoid chasing overheated pumps
    if float(macd_hist.iloc[-1]) > 0:
        score += 8
    if vol_ratio >= 1.15:
        score += 7

    trend_label = "Bullish Momentum" if (ema20_val > ema50_val and live_price > ema20_val) else (
        "Support Reversal" if rsi_val < 46 else "Consolidation Breakout"
    )

    df = df.copy()
    df["ema20"] = ema20
    df["ema50"] = ema50
    df["rsi14"] = rsi.fillna(50.0)
    df["bb_upper"] = bb_upper
    df["bb_lower"] = bb_lower

    rr_t2 = round((target_2 - entry_mid) / max(entry_mid - stop_loss, 1e-9), 2)

    return {
        "df": df,
        "live_price": round_price(live_price, tick_size),
        "buy_low": buy_low,
        "buy_high": buy_high,
        "target_1": target_1,
        "target_2": target_2,
        "target_3": target_3,
        "stop_loss": stop_loss,
        "tick_size": tick_size,
        "ema9": round_price(float(ema9.iloc[-1]), tick_size),
        "ema20": round_price(ema20_val, tick_size),
        "ema50": round_price(ema50_val, tick_size),
        "rsi14": round(rsi_val, 2),
        "macd_hist": float(macd_hist.iloc[-1]),
        "atr14": atr14,
        "vol_ratio": vol_ratio,
        "swing_low": round_price(swing_low, tick_size),
        "swing_high": round_price(swing_high, tick_size),
        "setup_score": round(score, 1),
        "trend_label": trend_label,
        "rr_ratio": rr_t2,
    }


def fetch_tradingview_15m_signals() -> Dict[str, Dict[str, Any]]:
    """Fetch 15m technical ratings from TradingView Crypto Scanner for BINANCE Spot pairs."""
    cached = _get_cached("tv_15m", 120)
    if cached is not None:
        return cached

    results: Dict[str, Dict[str, Any]] = {}
    try:
        resp = requests.post(
            "https://scanner.tradingview.com/crypto/scan",
            json={
                "filter": [
                    {"left": "exchange", "operation": "equal", "right": "BINANCE"},
                    {"left": "name", "operation": "match", "right": "USDT$"},
                ],
                "columns": [
                    "name", "close", "Recommend.All|15", "RSI|15",
                    "EMA20|15", "EMA50|15", "BB.upper|15", "BB.lower|15",
                ],
                "sort": {"sortBy": "volume", "sortOrder": "desc"},
                "range": [0, 150],
            },
            headers={**HTTP_HEADERS, "Content-Type": "application/json"},
            timeout=10,
        )
        if resp.ok:
            for row in resp.json().get("data", []):
                vals = row.get("d", [])
                if not vals or len(vals) < 6:
                    continue
                pair = str(vals[0]).upper()
                rec = vals[2]
                rating_text = (
                    "Strong Buy" if (rec is not None and rec >= 0.45) else
                    "Buy" if (rec is not None and rec >= 0.1) else
                    "Neutral" if (rec is not None and rec > -0.1) else
                    "Sell"
                )
                results[pair] = {
                    "tv_recommend_15m": round(float(rec), 3) if rec is not None else 0.0,
                    "tv_rating_label": rating_text,
                    "tv_rsi_15m": round(float(vals[3]), 2) if vals[3] is not None else None,
                }
    except Exception:
        pass
    return _set_cached("tv_15m", results)


def fetch_coinmarketcap_data() -> Dict[str, Any]:
    """Fetch CoinMarketCap trending coins, top market cap movers, and EN crypto news."""
    cached = _get_cached("cmc_data", 180)
    if cached is not None:
        return cached

    trending: List[Dict[str, Any]] = []
    listings: Dict[str, Dict[str, Any]] = {}
    news: List[Dict[str, Any]] = []

    try:
        r_trend = requests.get(
            "https://api.coinmarketcap.com/data-api/v3/topsearch/rank",
            headers=HTTP_HEADERS,
            timeout=10,
        )
        if r_trend.ok:
            for item in r_trend.json().get("data", {}).get("cryptoTopSearchRanks", [])[:15]:
                trending.append({
                    "symbol": str(item.get("symbol", "")).upper(),
                    "name": item.get("name", ""),
                    "rank": item.get("rank"),
                    "change_24h": round(float(item.get("priceChange", {}).get("priceChange24h", 0)), 2),
                })
    except Exception:
        pass

    try:
        r_list = requests.get(
            "https://api.coinmarketcap.com/data-api/v3/cryptocurrency/listing",
            params={"start": 1, "limit": 60, "sortBy": "market_cap", "sortType": "desc", "convert": "USD"},
            headers=HTTP_HEADERS,
            timeout=10,
        )
        if r_list.ok:
            for item in r_list.json().get("data", {}).get("cryptoCurrencyList", []):
                sym = str(item.get("symbol", "")).upper()
                q = (item.get("quotes") or [{}])[0]
                listings[sym] = {
                    "name": item.get("name", sym),
                    "cmc_rank": item.get("cmcRank"),
                    "market_cap": q.get("marketCap"),
                    "pct_24h": round(float(q.get("percentChange24h", 0)), 2),
                }
    except Exception:
        pass

    try:
        r_news = requests.get(
            "https://api.coinmarketcap.com/content/v3/news",
            params={"page": 1, "size": 12, "language": "en"},
            headers=HTTP_HEADERS,
            timeout=10,
        )
        if r_news.ok:
            for art in r_news.json().get("data", []):
                meta = art.get("meta", {})
                title = (meta.get("title") or "").strip()
                if not title or any(ord(c) > 127 and c not in "’‘“”–—•🚀📈" for c in title[:25]):
                    # Keep clean English articles primarily
                    if not re.match(r"^[A-Za-z0-9\s\W]+$", title[:30]):
                        continue
                assets = [a.get("name", "") for a in art.get("assets", []) if a.get("type") == "coin"]
                news.append({
                    "source": "coinmarketcap",
                    "title": title,
                    "subtitle": (meta.get("subtitle") or "")[:200],
                    "url": meta.get("sourceUrl") or f"https://coinmarketcap.com/community/articles/{art.get('slug', '')}",
                    "coins": assets[:3],
                })
    except Exception:
        pass

    return _set_cached("cmc_data", {"trending": trending, "listings": listings, "news": news})


def fetch_moneycontrol_crypto_news() -> List[Dict[str, Any]]:
    """Fetch latest cryptocurrency news headlines from Moneycontrol."""
    cached = _get_cached("moneycontrol_news", 300)
    if cached is not None:
        return cached

    items: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    try:
        resp = requests.get(
            "https://www.moneycontrol.com/news/business/cryptocurrency/",
            headers=HTTP_HEADERS,
            timeout=12,
        )
        if resp.ok:
            soup = BeautifulSoup(resp.text, "html.parser")
            for a in soup.find_all("a", href=True):
                title = a.get_text(" ", strip=True)
                href = a["href"]
                if "/news/business/cryptocurrency/" in href and len(title) > 25:
                    if title.lower() in seen:
                        continue
                    seen.add(title.lower())
                    items.append({
                        "source": "moneycontrol",
                        "title": title,
                        "url": href,
                    })
                    if len(items) >= 12:
                        break
    except Exception:
        pass
    return _set_cached("moneycontrol_news", items)


def fetch_rss_items(url: str, source_name: str, limit: int = 8) -> List[Dict[str, Any]]:
    """Fetch RSS feed headlines cleanly."""
    items: List[Dict[str, Any]] = []
    try:
        resp = requests.get(url, headers=HTTP_HEADERS, timeout=10)
        if resp.ok:
            root = ET.fromstring(resp.text)
            for item in root.findall(".//item")[:limit]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                if title:
                    items.append({"source": source_name, "title": title, "url": link})
    except Exception:
        pass
    return items


def fetch_binance_square_and_cms_trends() -> List[Dict[str, Any]]:
    """Fetch Binance Square creator topic trends & official Binance listing/market announcements."""
    cached = _get_cached("square_trends", 240)
    if cached is not None:
        return cached

    items: List[Dict[str, Any]] = []
    # 1. Binance Square indexed creator topics via Google News RSS
    sq_rss = fetch_rss_items(
        "https://news.google.com/rss/search?q=site:binance.com/square+crypto&hl=en-IN&gl=IN&ceid=IN:en",
        "binance_square",
        limit=10,
    )
    items.extend(sq_rss)

    # 2. Binance CMS New Listings & Market Announcements
    try:
        r_cms = requests.get(
            "https://www.binance.com/bapi/composite/v1/public/cms/article/list/query",
            params={"type": 1, "catalogId": 48, "pageNo": 1, "pageSize": 6},
            headers=HTTP_HEADERS,
            timeout=10,
        )
        if r_cms.ok:
            for cat in r_cms.json().get("data", {}).get("catalogs", []):
                for art in cat.get("articles", [])[:5]:
                    items.append({
                        "source": "binance_cms",
                        "title": art.get("title", ""),
                        "url": f"https://www.binance.com/en-IN/support/announcement/{art.get('code', '')}",
                    })
    except Exception:
        pass

    return _set_cached("square_trends", items)


def discover_internet_ideas(sources_cfg: Optional[Dict[str, bool]] = None) -> List[Dict[str, Any]]:
    """Aggregate fresh crypto post ideas from CMC, Moneycontrol, TradingView, Binance Square, & RSS."""
    cfg = sources_cfg or {}
    discovered: List[Dict[str, Any]] = []

    if cfg.get("coinmarketcap", True):
        cmc = fetch_coinmarketcap_data()
        for t in cmc.get("trending", [])[:5]:
            sym = t["symbol"]
            discovered.append({
                "source": "coinmarketcap",
                "topic": f"${sym} ({t['name']}) trending #{t.get('rank')} on CoinMarketCap ({t.get('change_24h', 0):+.2f}% 24h)",
                "coin_symbol": sym,
                "notes": f"CoinMarketCap trending search surge for {t['name']} (${sym}). Analyze 15m Spot structure & community momentum.",
                "source_url": "https://coinmarketcap.com/trending-cryptocurrencies/",
                "post_mode": "auto",
            })
        for n in cmc.get("news", [])[:5]:
            coin = _extract_coin_from_text(n["title"])
            discovered.append({
                "source": "coinmarketcap",
                "topic": n["title"],
                "coin_symbol": coin,
                "notes": n.get("subtitle") or "CoinMarketCap breaking crypto news brief.",
                "source_url": n.get("url", "https://coinmarketcap.com/"),
                "post_mode": "insight",
            })

    if cfg.get("moneycontrol", True):
        for mc in fetch_moneycontrol_crypto_news()[:6]:
            coin = _extract_coin_from_text(mc["title"])
            discovered.append({
                "source": "moneycontrol",
                "topic": mc["title"],
                "coin_symbol": coin,
                "notes": "Moneycontrol Crypto Desk macro & regulatory highlight — convert into concise Binance Square insight.",
                "source_url": mc["url"],
                "post_mode": "insight",
            })

    if cfg.get("binance_square_trends", True):
        for sq in fetch_binance_square_and_cms_trends()[:6]:
            coin = _extract_coin_from_text(sq["title"])
            discovered.append({
                "source": sq["source"],
                "topic": sq["title"],
                "coin_symbol": coin,
                "notes": "Inspired by trending Binance Square creator discussions & Binance official announcements.",
                "source_url": sq.get("url", "https://www.binance.com/en-IN/square"),
                "post_mode": "insight",
            })

    if cfg.get("crypto_news_rss", True):
        for feed_name, feed_url in [
            ("cointelegraph", "https://cointelegraph.com/rss"),
            ("coindesk", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
        ]:
            for item in fetch_rss_items(feed_url, feed_name, limit=4):
                discovered.append({
                    "source": feed_name,
                    "topic": item["title"],
                    "coin_symbol": _extract_coin_from_text(item["title"]),
                    "notes": f"Latest headline from {feed_name.title()}.",
                    "source_url": item["url"],
                    "post_mode": "insight",
                })

    if cfg.get("tradingview_15m", True):
        tv = fetch_tradingview_15m_signals()
        strong_tv = [
            (pair, info) for pair, info in tv.items()
            if info.get("tv_recommend_15m", 0) >= 0.45
        ][:4]
        for pair, info in strong_tv:
            base = pair.replace("USDT", "")
            discovered.append({
                "source": "tradingview",
                "topic": f"${base} 15m TradingView Strong Buy rating (Score {info['tv_recommend_15m']}, RSI {info.get('tv_rsi_15m')})",
                "coin_symbol": base,
                "notes": f"TradingView 15m technical rating is {info['tv_rating_label']}. Evaluate Spot Buy Range & Targets.",
                "source_url": f"https://in.tradingview.com/symbols/{pair}/",
                "post_mode": "spot_signal",
            })

    return discovered


def _extract_coin_from_text(text: str) -> str:
    """Heuristically extract major crypto ticker from headline text."""
    t = text.upper()
    mapping = [
        ("BITCOIN", "BTC"), ("BTC", "BTC"),
        ("ETHEREUM", "ETH"), ("ETH", "ETH"),
        ("SOLANA", "SOL"), ("SOL", "SOL"),
        ("BINANCE", "BNB"), ("BNB", "BNB"),
        ("RIPPLE", "XRP"), ("XRP", "XRP"),
        ("CARDANO", "ADA"), ("ADA", "ADA"),
        ("DOGECOIN", "DOGE"), ("DOGE", "DOGE"),
        ("SHIBA", "SHIB"), ("SHIB", "SHIB"),
        ("AVALANCHE", "AVAX"), ("AVAX", "AVAX"),
        ("CHAINLINK", "LINK"), ("LINK", "LINK"),
        ("SUI", "SUI"), ("TON", "TON"), ("NEAR", "NEAR"),
        ("PEPE", "PEPE"), ("AAVE", "AAVE"), ("TRUMP", "TRUMP"),
    ]
    for keyword, ticker in mapping:
        if re.search(rf"\b{re.escape(keyword)}\b", t):
            return ticker
    return "BTC"


def scan_top_spot_setups(
    exclude_symbols: Optional[List[str]] = None,
    preferred_symbol: Optional[str] = None,
    limit: int = 8,
) -> List[Dict[str, Any]]:
    """Rank trending & liquid Binance Spot USDT crypto pairs using 15m klines, TradingView 15m, and CMC."""
    whitelist = get_spot_usdt_whitelist()
    tickers = fetch_binance_24h_tickers()
    tv_signals = fetch_tradingview_15m_signals()
    cmc = fetch_coinmarketcap_data()
    trending_syms = {t["symbol"] for t in cmc.get("trending", [])}
    cmc_listings = cmc.get("listings", {})
    excluded = {s.upper().lstrip("$") for s in (exclude_symbols or [])}
    pref_clean = preferred_symbol.upper().lstrip("$") if preferred_symbol else None

    pool_candidates = []
    for pair, info in whitelist.items():
        base = info["base"]
        if not base.isascii():
            continue
        tick = tickers.get(pair)
        if not tick:
            continue
        try:
            qvol = float(tick.get("quoteVolume", 0))
            pct_24h = float(tick.get("priceChangePercent", 0))
            last_px = float(tick.get("lastPrice", 0))
        except Exception:
            continue
        if last_px <= 0 or _is_pegged_stablecoin(tick):
            continue

        is_pref = bool(pref_clean and base == pref_clean)
        if not is_pref and base in excluded:
            continue

        is_cmc_trending = base in trending_syms
        tv_rec = tv_signals.get(pair, {}).get("tv_recommend_15m", 0.0)
        is_tv_strong = tv_rec >= 0.30
        is_gainer = pct_24h >= 4.0

        min_vol = 1_500_000
        if qvol < min_vol:
            continue

        pool_candidates.append((pair, info, qvol, pct_24h, is_pref, is_cmc_trending, tv_rec))

    # If >80 coins already excluded today, allow $500K+ Spot coins before repeating any coin
    if len(pool_candidates) < 8:
        seen_low = {c[0] for c in pool_candidates}
        for pair, info in whitelist.items():
            if pair in seen_low:
                continue
            base = info["base"]
            if not base.isascii() or base in excluded:
                continue
            tick = tickers.get(pair)
            if not tick or _is_pegged_stablecoin(tick):
                continue
            try:
                qvol = float(tick.get("quoteVolume", 0))
                pct_24h = float(tick.get("priceChangePercent", 0))
                last_px = float(tick.get("lastPrice", 0))
            except Exception:
                continue
            if last_px > 0 and qvol >= 500_000:
                tv_rec = tv_signals.get(pair, {}).get("tv_recommend_15m", 0.0)
                pool_candidates.append((pair, info, qvol, pct_24h, False, base in trending_syms, tv_rec))

    # Build a balanced shortlist: preferred + CMC trending + top Binance gainers + TV strong + top volume
    seen_pairs: Set[str] = set()
    shortlist = []

    def _extend_unique(items, cap):
        added = 0
        for it in items:
            if it[0] not in seen_pairs:
                seen_pairs.add(it[0])
                shortlist.append(it[:4])
                added += 1
                if added >= cap:
                    break

    _extend_unique([x for x in pool_candidates if x[4]], 1)
    # Trending altcoins first, then BTC/ETH if not excluded
    _extend_unique(
        sorted([x for x in pool_candidates if x[5]], key=lambda x: (0 if x[1]["base"] in ("BTC", "ETH") else 1, abs(x[3]), x[2]), reverse=True),
        8,
    )
    # Top 24h Binance Spot gainers (avoiding >65% vertical blowoffs)
    _extend_unique(
        sorted([x for x in pool_candidates if 3.0 <= x[3] <= 65.0], key=lambda x: x[3], reverse=True),
        7,
    )
    # Strong TradingView 15m Buy ratings
    _extend_unique(
        sorted([x for x in pool_candidates if x[6] >= 0.25], key=lambda x: (x[6], x[2]), reverse=True),
        5,
    )
    # High-liquidity majors/alts fallback
    _extend_unique(sorted(pool_candidates, key=lambda x: x[2], reverse=True), 5)

    analyzed: List[Dict[str, Any]] = []
    for pair, info, qvol, pct_24h in shortlist[:22]:
        try:
            df = fetch_15m_klines(pair, limit=100)
            if len(df) < 55:
                continue
            tech = compute_15m_technicals(df, tick_size=info["tick_size"])
            tv = tv_signals.get(pair, {})
            tv_rec = tv.get("tv_recommend_15m", 0.0)
            base = info["base"]

            composite_score = tech["setup_score"]
            if tv_rec >= 0.4:
                composite_score += 12
            elif tv_rec >= 0.1:
                composite_score += 6
            elif tv_rec <= -0.4:
                composite_score -= 8
            if base in trending_syms:
                composite_score += 14
            if 4.0 <= pct_24h <= 35.0:
                composite_score += 9
            elif pct_24h > 35.0:
                composite_score += 4
            # Slight diversity boost for trending altcoins so BTC/ETH don't monopolize every scan
            if base not in ("BTC", "ETH") and (base in trending_syms or pct_24h >= 5.0):
                composite_score += 5

            cmc_info = cmc_listings.get(base, {})
            analyzed.append({
                "symbol": base,
                "name": cmc_info.get("name", base),
                "pair": pair,
                "pct_24h": round(pct_24h, 2),
                "quote_volume_24h": round(qvol, 0),
                "cmc_trending": base in trending_syms,
                "cmc_rank": cmc_info.get("cmc_rank"),
                "tv_rating_label": tv.get("tv_rating_label", "Neutral"),
                "tv_recommend_15m": tv_rec,
                "composite_score": round(composite_score, 1),
                **tech,
            })
        except Exception:
            continue

    analyzed.sort(
        key=lambda x: (
            1 if (pref_clean and x["symbol"] == pref_clean) else 0,
            x["composite_score"],
        ),
        reverse=True,
    )
    return analyzed[:limit]


def get_live_spot_prices(symbols: List[str]) -> Dict[str, float]:
    """Return latest Binance Spot USDT price for given coin symbols."""
    if not symbols:
        return {}
    tickers = fetch_binance_24h_tickers()
    out: Dict[str, float] = {}
    for sym in symbols:
        clean = sym.upper().lstrip("$")
        tick = tickers.get(f"{clean}USDT")
        if tick:
            try:
                out[clean] = float(tick["lastPrice"])
            except Exception:
                pass
    return out
