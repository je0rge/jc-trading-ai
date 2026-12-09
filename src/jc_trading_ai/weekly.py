import html
import time
import requests
from jc_trading_ai.config import settings
from jc_trading_ai.fetchers import _fetch_ohlcv_with_fallback, format_usd_php
from jc_trading_ai.portfolio import (
    get_last_heartbeat,
    load_closed_trades,
    load_positions,
    sync_telegram_commands,
)

def _check_system_health() -> tuple[str, str]:
    last_hb = get_last_heartbeat()
    if last_hb is None:
        hb_status = "⚠️ No recent scan heartbeat recorded yet"
    else:
        mins_ago = int((time.time() - last_hb) / 60)
        if mins_ago <= 45:
            hb_status = f"✅ Active (last scan {mins_ago}m ago)"
        else:
            hb_status = f"⚠️ Delayed (last scan {mins_ago}m ago — check GitHub Actions)"

    try:
        _fetch_ohlcv_with_fallback("BTC/USDT", timeframe="15m", limit=3)
        feed_status = "✅ Kraken/Bybit feed healthy"
    except Exception as exc:
        feed_status = f"❌ Feed error: {html.escape(str(exc))}"

    return hb_status, feed_status

def generate_weekly_report(days: int = 7) -> str:
    sync_telegram_commands()
    open_positions = load_positions()
    all_closed = load_closed_trades()

    cutoff = time.time() - (days * 86400)
    recent = [t for t in all_closed if float(t.get("closed_at", 0)) >= cutoff]

    hb_status, feed_status = _check_system_health()

    lines = [
        f"🗓️ <b>WEEKLY STRATEGY &amp; HEALTH REPORT ({days}D)</b>",
        "\n🩺 <b>System Health:</b>",
        f"• <b>Scanner:</b> {hb_status}",
        f"• <b>Market Data:</b> {feed_status}",
        f"• <b>Open Holdings:</b> <code>{len(open_positions)}</code> active",
        f"\n📈 <b>Closed Trades Summary ({days}d):</b>",
    ]

    if not recent:
        lines.append("• No trades closed in the last 7 days.")
        lines.append("• <i>Tip: Log exits via <code>/sell PAIR EXIT_PRICE</code> in Telegram to track weekly PnL.</i>")
    else:
        round_trip_fee_pct = settings.spot_fee_pct * 2.0
        net_trades = []
        for t in recent:
            gross_pct = float(t["pnl_pct"])
            net_pct = round(gross_pct - round_trip_fee_pct, 2)
            net_usd = None
            if t.get("pnl_usd") is not None:
                entry = float(t.get("entry_price") or 0.0)
                exit_px = float(t.get("exit_price") or 0.0)
                qty = float(t.get("qty") or 0.0)
                if qty > 0 and entry > 0:
                    fee_usd = (entry + exit_px) * qty * (settings.spot_fee_pct / 100.0)
                    net_usd = round(float(t["pnl_usd"]) - fee_usd, 2)
                else:
                    net_usd = round(float(t["pnl_usd"]), 2)
            net_trades.append({**t, "pnl_pct": net_pct, "pnl_usd": net_usd})

        total = len(net_trades)
        wins = [t for t in net_trades if float(t["pnl_pct"]) > 0]
        win_rate = (len(wins) / total) * 100.0
        avg_pnl = sum(float(t["pnl_pct"]) for t in net_trades) / total
        best = max(net_trades, key=lambda x: float(x["pnl_pct"]))
        worst = min(net_trades, key=lambda x: float(x["pnl_pct"]))

        avg_sign = "+" if avg_pnl >= 0 else ""
        best_sign = "+" if float(best["pnl_pct"]) >= 0 else ""
        worst_sign = "+" if float(worst["pnl_pct"]) >= 0 else ""

        best_asset = html.escape(str(best["asset"]))
        worst_asset = html.escape(str(worst["asset"]))

        best_usd = f" / <code>{format_usd_php(float(best['pnl_usd']), signed=True)}</code>" if best.get(
            "pnl_usd") is not None else ""

        worst_usd = f" / <code>{format_usd_php(float(worst['pnl_usd']), signed=True)}</code>" if worst.get(
            "pnl_usd") is not None else ""

        summary_lines = [
            f"• <b>Closed Trades:</b> <code>{total}</code> (<code>{len(wins)}W</code> / <code>{total - len(wins)}L</code>)",
            f"• <b>Win Rate:</b> <code>{win_rate:.1f}%</code>",
            f"• <b>Avg Return / Trade:</b> <code>{avg_sign}{avg_pnl:.2f}%</code>",
        ]

        usd_trades = [float(t["pnl_usd"]) for t in net_trades if t.get("pnl_usd") is not None]
        if usd_trades:
            net_usd = sum(usd_trades)
            summary_lines.append(
                f"• <b>Net Realized PnL ({len(usd_trades)} sized):</b> <code>{format_usd_php(net_usd, signed=True)}</code>"
            )

        summary_lines.extend(
            [
                f"• <b>Best Trade:</b> <code>{best_asset}</code> (<code>{best_sign}{best['pnl_pct']}%</code>{best_usd})",
                f"• <b>Worst Trade:</b> <code>{worst_asset}</code> (<code>{worst_sign}{worst['pnl_pct']}%</code>{worst_usd})",
            ]
        )
        lines.extend(summary_lines)

    return "\n".join(lines)

def send_weekly_report(days: int = 7) -> str:
    message = generate_weekly_report(days=days)
    url = "https://" + "api.telegram.org" + "/bot" + settings.telegram_bot_token + "/sendMessage"
    resp = requests.post(
        url,
        json={
            "chat_id": settings.telegram_chat_id,
            "text": message,
            "parse_mode": "HTML",
        },
        timeout=15,
    )
    if not resp.ok:
        raise RuntimeError(f"Telegram API error ({resp.status_code}): {resp.text}")
    print("Sent weekly Telegram strategy & health report.")
    return message
