import html
import pandas as pd
import requests
from langchain_google_genai import ChatGoogleGenerativeAI
from jc_trading_ai.config import settings
from jc_trading_ai.fetchers import _fetch_ohlcv_with_fallback, get_crypto_scan_universe, format_usd_php
from jc_trading_ai.indicators import compute_indicators
from jc_trading_ai.portfolio import sync_telegram_commands

def _get_crypto_snapshot(symbol: str, is_pinned: bool) -> dict:
    ohlcv_1h = _fetch_ohlcv_with_fallback(symbol, timeframe="1h", limit=50)
    ohlcv_15m = _fetch_ohlcv_with_fallback(symbol, timeframe="15m", limit=30)

    cols = ["ts", "Open", "High", "Low", "Close", "Volume"]
    df_1h = pd.DataFrame(ohlcv_1h, columns=cols)
    df_15m = pd.DataFrame(ohlcv_15m, columns=cols)

    h1 = compute_indicators(df_1h, min_volume_ratio=0.0)
    m15 = compute_indicators(df_15m, min_volume_ratio=0.0)

    price_now = float(df_1h["Close"].iloc[-1])
    price_24h_ago = float(df_1h["Close"].iloc[-25]) if len(df_1h) >= 25 else float(df_1h["Close"].iloc[0])
    change_24h = ((price_now - price_24h_ago) / price_24h_ago) * 100.0
    trend = "BULLISH" if price_now > h1["ema_21"] else "BEARISH"

    return {
        "asset": symbol,
        "pinned": is_pinned,
        "price": round(price_now, 4),
        "change_24h_pct": round(change_24h, 2),
        "h1_trend": trend,
        "h1_rsi": h1["rsi_14"],
        "m15_vol_ratio": m15["volume_ratio"],
    }

def collect_market_snapshots() -> list[dict]:
    pinned_set = {s.strip().upper() for s in settings.crypto_symbols}
    universe = get_crypto_scan_universe()
    snapshots: list[dict] = []

    for sym in universe:
        try:
            snapshots.append(_get_crypto_snapshot(sym, is_pinned=(sym in pinned_set)))
        except Exception as exc:
            print(f"[Digest Crypto Error] {sym}: {exc}")

    return snapshots

def collect_holdings_snapshots(positions: dict[str, dict], market_lookup: dict[str, dict]) -> list[dict]:
    holdings_data: list[dict] = []
    for sym, pos in positions.items():
        entry = float(pos["entry_price"])
        sl = float(pos["stop_loss"])
        tp = float(pos["take_profit"])
        qty = float(pos["qty"]) if pos.get("qty") is not None else None

        curr_price = None
        if sym in market_lookup:
            curr_price = float(market_lookup[sym]["price"])
        else:
            try:
                ohlcv = _fetch_ohlcv_with_fallback(sym, timeframe="15m", limit=5)
                curr_price = float(ohlcv[-1][4])
            except Exception as exc:
                print(f"[Digest Holding Price Error] {sym}: {exc}")

        pnl_pct = round(((curr_price - entry) / entry) * 100.0, 2) if (curr_price is not None and entry > 0) else None
        pnl_usd = round((curr_price - entry) * qty, 2) if (curr_price is not None and qty is not None) else None

        holdings_data.append(
            {
                "asset": sym,
                "qty": qty,
                "entry_price": entry,
                "current_price": curr_price,
                "unrealized_pnl_pct": pnl_pct,
                "unrealized_pnl_usd": pnl_usd,
                "stop_loss": sl,
                "take_profit": tp,
            }
        )
    return holdings_data

def _format_snapshot_line(s: dict) -> str:
    arrow = "🟢" if s["change_24h_pct"] >= 0 else "🔴"
    sign = "+" if s["change_24h_pct"] >= 0 else ""
    asset = html.escape(str(s["asset"]))
    trend = html.escape(str(s["h1_trend"]))
    return (
        f"{arrow} <b>{asset}</b>: <code>{s['price']}</code> ({sign}{s['change_24h_pct']}%) | "
        f"1h: <b>{trend}</b> | RSI: <code>{s['h1_rsi']}</code> | Vol: <code>{s['m15_vol_ratio']}x</code>"
    )

def _format_holding_line(h: dict) -> str:
    asset = html.escape(str(h["asset"]))
    qty_str = f" (<code>{h['qty']:g}</code>)" if h.get("qty") is not None else ""
    if h["current_price"] is None or h["unrealized_pnl_pct"] is None:
        return (
            f"⚪ <b>{asset}</b>{qty_str}: Entry <code>{h['entry_price']}</code> (Price unavailable) | "
            f"SL <code>{h['stop_loss']}</code> / TP <code>{h['take_profit']}</code>"
        )

    pnl = h["unrealized_pnl_pct"]
    arrow = "🟢" if pnl >= 0 else "🔴"
    sign = "+" if pnl >= 0 else ""
    usd_str = ""
    if h.get("unrealized_pnl_usd") is not None:
        usd_str = f" / <code>{format_usd_php(float(h['unrealized_pnl_usd']), signed=True)}</code>"

    return (
        f"{arrow} <b>{asset}</b>{qty_str}: <code>{h['current_price']}</code> "
        f"({sign}{pnl}%{usd_str} vs <code>{h['entry_price']}</code>) | "
        f"SL <code>{h['stop_loss']}</code> / TP <code>{h['take_profit']}</code>"
    )

def generate_digest_message(snapshots: list[dict], holdings: list[dict] | None = None) -> str:
    holdings = holdings or []
    if not snapshots and not holdings:
        return "📊 <b>Daily Crypto Digest</b>\nNo market data could be retrieved today."

    pinned = [s for s in snapshots if s.get("pinned")]
    dynamic = [s for s in snapshots if not s.get("pinned")]
    top_movers = sorted(dynamic, key=lambda x: abs(x["change_24h_pct"]), reverse=True)[:5]

    lines = ["📊 <b>DAILY CRYPTO DIGEST</b>"]

    if holdings:
        lines.append("\n💼 <b>Open Holdings:</b>")
        total_portfolio_usd = 0.0
        total_unrealized_usd = 0.0
        has_any_qty = False

        for h in holdings:
            lines.append(_format_holding_line(h))
            if h.get("qty") is not None and h.get("current_price") is not None:
                qty_val = float(h["qty"])
                curr_val = float(h["current_price"])
                total_portfolio_usd += curr_val * qty_val
                if h.get("unrealized_pnl_usd") is not None:
                    total_unrealized_usd += float(h["unrealized_pnl_usd"])
                has_any_qty = True

        if has_any_qty:
            lines.append(
                f"📦 <b>Total Portfolio Value:</b> <code>{format_usd_php(total_portfolio_usd, signed=False)}</code>"
            )
            lines.append(
                f"💰 <b>Total Unrealized PnL:</b> <code>{format_usd_php(total_unrealized_usd, signed=True)}</code>"
            )

    if pinned:
        lines.append("\n📌 <b>Pinned Watchlist:</b>")
        for s in pinned:
            lines.append(_format_snapshot_line(s))

    if top_movers:
        lines.append("\n🔥 <b>Top-Volume Movers (24h):</b>")
        for s in top_movers:
            lines.append(_format_snapshot_line(s))

    ai_context = {
        "open_holdings": holdings,
        "pinned_watchlist": pinned,
        "top_volume_movers": top_movers,
    }
    try:
        llm = ChatGoogleGenerativeAI(
            model=settings.gemini_model,
            google_api_key=settings.gemini_api_key,
        )
        prompt = (
            "Summarize this morning crypto digest in 2-3 short, actionable bullet points "
            "(prioritize risk/profit status on any open_holdings first, then strongest 1h trend leaders and top-volume movers). "
            "Keep it under 75 words and use plain text bullets:\n"
            f"{ai_context}"
        )
        raw_text = _extract_llm_text(llm.invoke(prompt).content)
        summary = html.escape(raw_text)
        lines.append("\n🧠 <b>AI Takeaways:</b>")
        lines.append(summary)
    except Exception as exc:
        print(f"[Digest Gemini Warning] Falling back to raw metrics: {exc}")
        lines.append("\n⚠️ <i>AI summary temporarily unavailable (rate limit). Raw metrics shown above.</i>")

    return "\n".join(lines)

def send_daily_digest() -> str:
    positions = sync_telegram_commands()
    snapshots = collect_market_snapshots()
    market_lookup = {s["asset"]: s for s in snapshots}
    holdings = collect_holdings_snapshots(positions, market_lookup)

    message = generate_digest_message(snapshots, holdings=holdings)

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
    print("Sent daily Telegram crypto digest.")
    return message

def _extract_llm_text(content) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and "text" in block:
                parts.append(str(block["text"]))
        return "\n".join(parts).strip()
    return str(content).strip()