"""Thread-safe 15-minute Binance Spot candlestick chart generator with Entry/TP/SL overlays."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.ticker
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.patches import Rectangle
import numpy as np
import pandas as pd

from config import CHARTS_DIR
from market_research import format_price


def generate_15m_chart(
    df: pd.DataFrame,
    symbol: str,
    live_price: float,
    tick_size: Optional[float] = None,
    levels: Optional[Dict[str, float]] = None,
    post_type: str = "spot_signal",
    tv_rating: str = "",
) -> Path:
    """Render a dark-theme 15m candlestick chart PNG with optional Buy/T1/T2/T3/SL overlays."""
    plot_df = df.tail(68).reset_index(drop=True)
    n = len(plot_df)
    x = np.arange(n)

    fig = Figure(figsize=(12, 6.75), dpi=115, facecolor="#0B0E11")
    FigureCanvasAgg(fig)

    gs = fig.add_gridspec(2, 1, height_ratios=[3.6, 1.15], hspace=0.08, left=0.06, right=0.86, top=0.88, bottom=0.09)
    ax = fig.add_subplot(gs[0])
    ax_vol = fig.add_subplot(gs[1], sharex=ax)

    for a in (ax, ax_vol):
        a.set_facecolor("#12161C")
        a.tick_params(colors="#848E9C", labelsize=8.5)
        for spine in a.spines.values():
            spine.set_color("#2B3139")
        a.grid(True, color="#1E2329", linestyle="-", linewidth=0.6, alpha=0.85)
        a.yaxis.tick_right()

    # Draw candlesticks
    candle_width = 0.62
    for idx, row in plot_df.iterrows():
        o, h, l, c = row["open"], row["high"], row["low"], row["close"]
        bull = c >= o
        color = "#0ECB81" if bull else "#F6465D"
        ax.plot([idx, idx], [l, h], color=color, linewidth=1.0, zorder=2)
        body_low = min(o, c)
        body_h = max(abs(c - o), (h - l) * 0.015)
        ax.add_patch(
            Rectangle((idx - candle_width / 2, body_low), candle_width, body_h, facecolor=color, edgecolor=color, zorder=3)
        )
        ax_vol.bar(idx, row["volume"], width=0.62, color=color, alpha=0.55, zorder=2)

    # EMA20 & EMA50 overlays
    if "ema20" in plot_df.columns:
        ax.plot(x, plot_df["ema20"], color="#F0B90B", linewidth=1.35, label="EMA 20", zorder=4)
    if "ema50" in plot_df.columns:
        ax.plot(x, plot_df["ema50"], color="#3B82F6", linewidth=1.35, label="EMA 50", zorder=4)

    # Right projection area for target labels
    right_x = n + 7
    ax.set_xlim(-1, right_x)

    y_vals = list(plot_df["low"]) + list(plot_df["high"])

    # Draw Buy Zone, T1, T2, T3, Stop Loss for Spot signals
    if levels and post_type == "spot_signal":
        bl = levels["buy_low"]
        bh = levels["buy_high"]
        t1 = levels["target_1"]
        t2 = levels["target_2"]
        t3 = levels["target_3"]
        sl = levels["stop_loss"]
        y_vals.extend([sl, t3])

        ax.axhspan(bl, bh, xmin=0.0, xmax=1.0, color="#0ECB81", alpha=0.14, zorder=1)
        ax.axhline(bl, color="#0ECB81", linestyle=":", linewidth=0.9, alpha=0.7)
        ax.axhline(bh, color="#0ECB81", linestyle=":", linewidth=0.9, alpha=0.7)
        ax.text(
            1.2,
            (bl + bh) / 2,
            f" BUY ZONE: ${format_price(bl, tick_size)} - ${format_price(bh, tick_size)} ",
            color="#0ECB81",
            fontsize=8,
            fontweight="bold",
            va="center",
            bbox=dict(boxstyle="round,pad=0.2", facecolor="#0B0E11", edgecolor="#0ECB81", alpha=0.85),
            zorder=6,
        )

        overlays = [
            (t3, f"TP3  ${format_price(t3, tick_size)}", "#10B981"),
            (t2, f"TP2  ${format_price(t2, tick_size)}", "#2DD4BF"),
            (t1, f"TP1  ${format_price(t1, tick_size)}", "#38BDF8"),
            (sl, f"SL   ${format_price(sl, tick_size)}", "#F6465D"),
        ]
        for price_lvl, label_txt, col in overlays:
            ax.axhline(price_lvl, color=col, linestyle="--", linewidth=1.15, alpha=0.9, zorder=5)
            ax.text(
                n + 0.6,
                price_lvl,
                label_txt,
                color="#0B0E11" if col != "#F6465D" else "#FFFFFF",
                fontsize=8,
                fontweight="bold",
                va="center",
                bbox=dict(boxstyle="round,pad=0.22", facecolor=col, edgecolor="none"),
                zorder=7,
            )

    # Live price line
    ax.axhline(live_price, color="#F0B90B", linestyle="-", linewidth=1.0, alpha=0.85, zorder=5)
    ax.text(
        n + 0.6,
        live_price,
        f"LIVE ${format_price(live_price, tick_size)}",
        color="#0B0E11",
        fontsize=8,
        fontweight="bold",
        va="center",
        bbox=dict(boxstyle="round,pad=0.22", facecolor="#F0B90B", edgecolor="none"),
        zorder=8,
    )

    y_min, y_max = min(y_vals), max(y_vals)
    pad = max((y_max - y_min) * 0.08, live_price * 0.004)
    ax.set_ylim(y_min - pad, y_max + pad)
    ax.legend(loc="upper left", frameon=True, facecolor="#181A20", edgecolor="#2B3139", labelcolor="#EAECEF", fontsize=8)
    ax.tick_params(axis="x", labelbottom=False)

    # Volume (right axis) + RSI(14) (left axis)
    if "rsi14" in plot_df.columns:
        ax_rsi = ax_vol.twinx()
        ax_rsi.plot(x, plot_df["rsi14"], color="#A855F7", linewidth=1.2, label="RSI(14)")
        ax_rsi.axhline(70, color="#F6465D", linestyle=":", linewidth=0.7, alpha=0.6)
        ax_rsi.axhline(30, color="#0ECB81", linestyle=":", linewidth=0.7, alpha=0.6)
        ax_rsi.set_ylim(10, 90)
        ax_rsi.set_yticks([30, 50, 70])
        ax_rsi.tick_params(colors="#A855F7", labelsize=7.5)
        ax_rsi.yaxis.set_label_position("left")
        ax_rsi.yaxis.tick_left()
        ax_rsi.set_ylabel("RSI", color="#A855F7", fontsize=8, labelpad=4)
        for sp in ax_rsi.spines.values():
            sp.set_color("#2B3139")
    # Re-apply right-side ticks on ax_vol AFTER twinx() so volume never overlaps RSI
    ax_vol.yaxis.tick_right()
    ax_vol.yaxis.set_label_position("right")
    ax_vol.set_ylabel("Vol", color="#848E9C", fontsize=8)
    ax_vol.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(3))

    # Format X-axis timestamps sparsely
    step = max(1, n // 6)
    ticks = list(range(0, n, step))
    labels = [plot_df.loc[i, "timestamp"].strftime("%H:%M") for i in ticks]
    ax_vol.set_xticks(ticks)
    ax_vol.set_xticklabels(labels, color="#848E9C", fontsize=8)

    # Header & Footer (spaced cleanly to prevent overlap)
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    mode_tag = "SPOT ONLY" if post_type == "spot_signal" else "SPOT RADAR"
    tv_part = f"  |  TV 15m: {tv_rating}" if tv_rating else ""
    fig.text(
        0.06,
        0.935,
        f"${symbol} / USDT  •  15m  •  {mode_tag}",
        color="#EAECEF",
        fontsize=12.5,
        fontweight="bold",
    )
    fig.text(
        0.94,
        0.935,
        f"Live: ${format_price(live_price, tick_size)}{tv_part}  |  {now_str}",
        color="#F0B90B",
        fontsize=9,
        fontweight="bold",
        ha="right",
    )
    fig.text(
        0.06,
        0.02,
        "Sources: Binance Spot 15m • TradingView • CoinMarketCap  |  Spot Analysis Only — Not Financial Advice (DYOR)",
        color="#6C7582",
        fontsize=8,
    )

    filename = f"{symbol.lower()}_15m_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.png"
    out_path = CHARTS_DIR / filename
    fig.savefig(str(out_path), facecolor=fig.get_facecolor(), dpi=115)
    return out_path
