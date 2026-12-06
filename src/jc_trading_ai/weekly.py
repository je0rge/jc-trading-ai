import time
import requests
from jc_trading_ai.config import settings
from jc_trading_ai.fetchers import _fetch_ohlcv_with_fallback
from jc_trading_ai.portfolio import (
    get_last_heartbeat,
    load_closed_trades,
    load_positions,
    sync_telegram_commands,
)

def _check_system_health() -> tuple[str, str]:
    # 1. Check heartbeat freshness
    last_hb = get_last_heartbeat()
    if last_hb is None:
        hb_status = "⚠️ No recent scan heartbeat recorded yet"
    else:
        mins_ago = int((time.time() - last_hb) / 60)
        if mins_ago <= 45:
            hb_status = f"✅ Active (last scan {mins_ago}m ago)"
        else:
            hb_status = f"⚠️ Delayed (last scan {mins_ago}m ago — check GitHub Actions)"

    # 2. Check live exchange data feed
    try:
        _fetch_ohlcv_with_fallback("BTC/USDT", timeframe="15m", limit=3)
        feed_status = "✅ Kraken/Bybit feed healthy"
    except Exception as exc:
        feed_status = f"❌ Feed error: {exc}"

    return hb_status, feed_status

def generate_weekly_report(days: int = 7) -> str:
    sync_telegram_commands()
    open_positions = load_positions()
    all_closed = load_closed_trades()

    cutoff = time.time() - (days * 86400)
    recent = [t for t in all_closed if float(t.get("closed_at", 0)) >= cutoff]

    hb_status, feed_status = _check_system_health()

    lines = [
        f"🗓️ *WEEKLY STRATEGY & HEALTH REPORT ({days}D)*",
        "\n🩺 *System Health:*",
        f"• *Scanner:* {hb_status}",
        f"• *Market Data:* {feed_status}",
        f"• *Open Holdings:* `{len(open_positions)}` active",
        f"\n📈 *Closed Trades Summary ({days}d):*",
    ]

    if not recent:
        lines.append("• No trades closed in the last 7 days.")
        lines.append("• _Tip: Log exits via `/sell PAIR EXIT_PRICE` in Telegram to track weekly PnL._")
    else:
        total = len(recent)
        wins = [t for t in recent if float(t["pnl_pct"]) > 0]
        win_rate = (len(wins) / total) * 100.0
        avg_pnl = sum(float(t["pnl_pct"]) for t in recent) / total
        best = max(recent, key=lambda x: float(x["pnl_pct"]))
        worst = min(recent, key=lambda x: float(x["pnl_pct"]))

        avg_sign = "+" if avg_pnl >= 0 else ""
        best_sign = "+" if float(best["pnl_pct"]) >= 0 else ""
        worst_sign = "+" if float(worst["pnl_pct"]) >= 0 else ""

        lines.extend(
            [
                f"• *Closed Trades:* `{total}` (`{len(wins)}W` / `{total - len(wins)}L`)",
                f"• *Win Rate:* `{win_rate:.1f}%`",
                f"• *Avg Return / Trade:* `{avg_sign}{avg_pnl:.2f}%`",
                f"• *Best Trade:* `{best['asset']}` (`{best_sign}{best['pnl_pct']}%`)",
                f"• *Worst Trade:* `{worst['asset']}` (`{worst_sign}{worst['pnl_pct']}%`)",
            ]
        )

    return "\n".join(lines)

def send_weekly_report(days: int = 7) -> str:
    message = generate_weekly_report(days=days)
    url = "https://" + "api.telegram.org" + "/bot" + settings.telegram_bot_token + "/sendMessage"
    resp = requests.post(
        url,
        json={
            "chat_id": settings.telegram_chat_id,
            "text": message,
            "parse_mode": "Markdown",
        },
        timeout=15,
    )
    resp.raise_for_status()
    print("Sent weekly Telegram strategy & health report.")
    return message
