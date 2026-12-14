import html
import json
import time
from pathlib import Path
from urllib.parse import quote
import pandas as pd
import requests
from jc_trading_ai.config import settings
from jc_trading_ai.fetchers import _fetch_ohlcv_with_fallback, format_usd_php
from jc_trading_ai.indicators import compute_indicators
from jc_trading_ai.notifier import send_telegram_alert
from jc_trading_ai.schemas import IntradaySignal

_LOCAL_PORTFOLIO_FILE = Path(__file__).resolve().parents[2] / ".jc_portfolio.json"
_REDIS_PORTFOLIO_KEY = "jc:portfolio:positions"
_REDIS_OFFSET_KEY = "jc:telegram:last_update_id"
_in_memory_offset: int = 0
_REDIS_HISTORY_KEY = "jc:portfolio:closed_history"
_REDIS_HEARTBEAT_KEY = "jc:system:last_heartbeat"
_LOCAL_OFFSET_FILE = _LOCAL_PORTFOLIO_FILE.with_name("telegram_offset.txt")
_TELEGRAM_OFFSET_KEY = "jc_trading_ai:telegram_offset"

def record_heartbeat() -> None:
    now_str = str(time.time())
    if _upstash_enabled():
        try:
            _redis_set(_REDIS_HEARTBEAT_KEY, now_str)
            return
        except Exception:
            pass
    Path(".jc_heartbeat").write_text(now_str, encoding="utf-8")

def get_last_heartbeat() -> float | None:
    if _upstash_enabled():
        try:
            raw = _redis_get(_REDIS_HEARTBEAT_KEY)
            return float(raw) if raw else None
        except Exception:
            pass
    hb = Path(".jc_heartbeat")
    return float(hb.read_text(encoding="utf-8")) if hb.exists() else None

def load_closed_trades() -> list[dict]:
    if _upstash_enabled():
        try:
            raw = _redis_get(_REDIS_HISTORY_KEY)
            return json.loads(raw) if raw else []
        except Exception as exc:
            print(f"[Portfolio Warning] History load failed: {exc}")
    hist_file = Path(".jc_closed_history.json")
    return json.loads(hist_file.read_text(encoding="utf-8")) if hist_file.exists() else []

def _append_closed_trade(record: dict) -> None:
    history = load_closed_trades()
    history.append(record)
    # Keep last 200 closed trades
    serialized = json.dumps(history[-200:])
    if _upstash_enabled():
        try:
            _redis_set(_REDIS_HISTORY_KEY, serialized)
            return
        except Exception as exc:
            print(f"[Portfolio Warning] History save failed: {exc}")
    Path(".jc_closed_history.json").write_text(serialized, encoding="utf-8")

def _upstash_enabled() -> bool:
    return bool(settings.upstash_redis_rest_url and settings.upstash_redis_rest_token)

def _upstash_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.upstash_redis_rest_token}"}

def _redis_get(key: str) -> str | None:
    if not _upstash_enabled():
        return None
    url = f"{settings.upstash_redis_rest_url.rstrip('/')}/get/{quote(key, safe='')}"
    resp = requests.get(url, headers=_upstash_headers(), timeout=5)
    resp.raise_for_status()
    return resp.json().get("result")

def _redis_set(key: str, value: str) -> None:
    if not _upstash_enabled():
        return
    url = f"{settings.upstash_redis_rest_url.rstrip('/')}/set/{quote(key, safe='')}/{quote(value, safe='')}"
    resp = requests.get(url, headers=_upstash_headers(), timeout=5)
    resp.raise_for_status()

def load_positions() -> dict[str, dict]:
    if _upstash_enabled():
        try:
            raw = _redis_get(_REDIS_PORTFOLIO_KEY)
            return json.loads(raw) if raw else {}
        except Exception as exc:
            print(f"[Portfolio Warning] Redis load failed, using local file: {exc}")

    if _LOCAL_PORTFOLIO_FILE.exists():
        return json.loads(_LOCAL_PORTFOLIO_FILE.read_text(encoding="utf-8"))
    return {}

def save_positions(positions: dict[str, dict]) -> None:
    serialized = json.dumps(positions)
    if _upstash_enabled():
        try:
            _redis_set(_REDIS_PORTFOLIO_KEY, serialized)
            return
        except Exception as exc:
            print(f"[Portfolio Warning] Redis save failed, using local file: {exc}")

    _LOCAL_PORTFOLIO_FILE.write_text(serialized, encoding="utf-8")

def _get_last_offset() -> int:
    if _upstash_enabled():
        try:
            resp = requests.get(
                f"{settings.upstash_redis_rest_url}/get/{_TELEGRAM_OFFSET_KEY}",
                headers={"Authorization": f"Bearer {settings.upstash_redis_rest_token}"},
                timeout=8,
            )
            data = resp.json()
            if data.get("result") is not None:
                return int(data["result"])
        except Exception:
            pass

    offset_file = _LOCAL_PORTFOLIO_FILE.with_name("telegram_offset.txt")
    if offset_file.exists():
        try:
            return int(offset_file.read_text(encoding="utf-8").strip())
        except ValueError:
            return _in_memory_offset
    return _in_memory_offset

def _set_last_offset(offset: int) -> None:
    global _in_memory_offset
    _in_memory_offset = offset

    # Always write to local disk as a reliable backup on VPS/EC2
    try:
        _LOCAL_PORTFOLIO_FILE.with_name("telegram_offset.txt").write_text(
            str(offset), encoding="utf-8"
        )
    except Exception:
        pass

    if _upstash_enabled():
        try:
            requests.get(
                f"{settings.upstash_redis_rest_url}/set/{_TELEGRAM_OFFSET_KEY}/{offset}",
                headers={"Authorization": f"Bearer {settings.upstash_redis_rest_token}"},
                timeout=8,
            )
        except Exception:
            pass

def _reply_telegram(text: str) -> None:
    url = "https://" + "api.telegram.org" + "/bot" + settings.telegram_bot_token + "/sendMessage"
    resp = requests.post(
        url,
        json={
            "chat_id": settings.telegram_chat_id,
            "text": text,
            "parse_mode": "HTML",
        },
        timeout=10,
    )
    if not resp.ok:
        raise RuntimeError(f"Telegram API error ({resp.status_code}): {resp.text}")

def _compute_default_levels(symbol: str, entry: float) -> tuple[float, float]:
    try:
        ohlcv = _fetch_ohlcv_with_fallback(symbol, timeframe="15m", limit=40)
        df = pd.DataFrame(ohlcv, columns=["ts", "Open", "High", "Low", "Close", "Volume"])
        ind = compute_indicators(df, min_volume_ratio=0.0)
        atr = float(ind["atr_14"])
        if atr > 0:
            return round(entry - 1.5 * atr, 4), round(entry + 3.5 * atr, 4)
    except Exception:
        pass
    return round(entry * 0.97, 4), round(entry * 1.05, 4)

def _format_positions_summary(positions: dict[str, dict]) -> str:
    if not positions:
        return "📭 <b>Open Positions:</b> None\nSend <code>/buy BTC/USDT 95000</code> or <code>/buy BTC/USDT 95000 0.05</code> to track a position."

    lines = ["💼 <b>OPEN POSITIONS</b>\n"]
    total_portfolio_usd = 0.0
    total_unrealized_usd = 0.0
    has_any_qty = False

    for sym, pos in positions.items():
        safe_sym = html.escape(sym)
        entry = float(pos["entry_price"])
        qty = float(pos["qty"]) if pos.get("qty") is not None else None
        qty_label = f" (<code>{qty:g}</code>)" if qty is not None else ""
        dry_badge = " <code>[DRY-RUN]</code>" if pos.get("dry_run") else ""

        try:
            ohlcv = _fetch_ohlcv_with_fallback(sym, timeframe="15m", limit=5)
            curr_price = float(ohlcv[-1][4])
            round_trip_fee_pct = settings.spot_fee_pct * 2.0
            gross_pnl_pct = ((curr_price - entry) / entry) * 100.0 if entry > 0 else 0.0
            pnl_pct = round(gross_pnl_pct - round_trip_fee_pct, 2)
            sign = "+" if pnl_pct >= 0 else ""
            icon = "🟢" if pnl_pct >= 0 else "🔴"

            usd_str = ""
            if qty is not None and qty > 0:
                curr_val = curr_price * qty
                fee_usd = (entry + curr_price) * qty * (settings.spot_fee_pct / 100.0)
                pnl_usd = round(((curr_price - entry) * qty) - fee_usd, 2)

                total_portfolio_usd += curr_val
                total_unrealized_usd += pnl_usd
                has_any_qty = True
                usd_str = f" / <code>{format_usd_php(pnl_usd, signed=True)}</code>"

            gross_sign = "+" if gross_pnl_pct >= 0 else ""
            lines.append(
                f"{icon} <b>{safe_sym}</b>{qty_label}{dry_badge} | Entry: <code>{entry}</code> | Now: <code>{curr_price}</code>\n"
                f"   Net: <code>{sign}{pnl_pct:.2f}%</code>{usd_str} (Gross: <code>{gross_sign}{gross_pnl_pct:.2f}%</code>)\n"
                f"   SL: <code>{pos['stop_loss']}</code> | TP: <code>{pos['take_profit']}</code>"
            )
        except Exception:
            lines.append(
                f"⚪ <b>{safe_sym}</b>{qty_label}{dry_badge} | Entry: <code>{entry}</code> | "
                f"SL: <code>{pos['stop_loss']}</code> | TP: <code>{pos['take_profit']}</code>"
            )

    if has_any_qty:
        lines.append(
            f"\n📦 <b>Total Portfolio Value:</b> <code>{format_usd_php(total_portfolio_usd, signed=False)}</code>"
        )
        lines.append(
            f"💰 <b>Total Unrealized PnL:</b> <code>{format_usd_php(total_unrealized_usd, signed=True)}</code>"
        )

    return "\n".join(lines)

def _format_status_summary(positions: dict[str, dict]) -> str:
    last_hb = get_last_heartbeat()
    if last_hb is None:
        hb_str = "⚠️ No scan heartbeat recorded yet"
    else:
        mins_ago = int((time.time() - last_hb) / 60)
        hb_str = (
            f"✅ Active (<code>{mins_ago}m</code> ago)"
            if mins_ago <= 45
            else f"⚠️ Delayed (<code>{mins_ago}m</code> ago)"
        )

    if settings.auto_trade_enabled:
        trade_mode = (
            f"🟡 Enabled (DRY-RUN | Max <code>${settings.max_trade_usdt:g}</code>)"
            if settings.auto_trade_dry_run
            else f"🟢 LIVE (Max <code>${settings.max_trade_usdt:g}</code> | Max <code>{settings.max_open_positions}</code> pos)"
        )
    else:
        trade_mode = "⚪ Disabled (Alerts only)"

    watchlist_str = html.escape(", ".join(settings.crypto_symbols)) or "None"
    storage_str = "Upstash Redis" if _upstash_enabled() else "Local JSON"

    return (
        "📡 <b>JC-TRADING-AI STATUS</b>\n\n"
        f"• <b>Scanner:</b> {hb_str}\n"
        f"• <b>Open Holdings:</b> <code>{len(positions)}</code> active\n"
        f"• <b>Coins.ph Auto-Trade:</b> {trade_mode}\n"
        f"• <b>State Storage:</b> <code>{storage_str}</code>\n"
        f"• <b>Pinned Watchlist:</b> <code>{watchlist_str}</code>"
    )

def sync_telegram_commands() -> dict[str, dict]:
    """Polls Telegram getUpdates for /buy, /sell, and /positions commands."""
    from jc_trading_ai.executor import sync_filled_tp_orders
    for tp_fill in sync_filled_tp_orders():
        pnl_usd = tp_fill.get("pnl_usd")
        usd_part = f" (<code>{format_usd_php(pnl_usd, signed=True)}</code>)" if pnl_usd is not None else ""
        sign = "+" if tp_fill["pnl_pct"] >= 0 else ""
        _reply_telegram(
            f"🎯 <b>Coins.ph Take-Profit Filled: {html.escape(tp_fill['asset'])}</b>\n"
            f"• <b>Entry:</b> <code>{tp_fill['entry_price']}</code> → <b>Exit:</b> <code>{tp_fill['exit_price']}</code>\n"
            f"• <b>Realized PnL:</b> <code>{sign}{tp_fill['pnl_pct']}%</code>{usd_part}"
        )
    positions = load_positions()
    last_offset = _get_last_offset()
    url = "https://" + "api.telegram.org" + "/bot" + settings.telegram_bot_token + "/getUpdates"

    try:
        params = {"timeout": 1}
        if last_offset > 0:
            params["offset"] = last_offset + 1
        resp = requests.get(url, params=params, timeout=10)
        resp.raise_for_status()
        updates = resp.json().get("result", [])
    except Exception as exc:
        print(f"[Telegram Sync Warning] getUpdates failed: {exc}")
        return positions

    max_update_id = last_offset
    changed = False

    for upd in updates:
        upd_id = int(upd.get("update_id", 0))
        max_update_id = max(max_update_id, upd_id)

        msg = upd.get("message") or {}
        chat_id = str(msg.get("chat", {}).get("id", ""))
        if chat_id != str(settings.telegram_chat_id):
            continue  # Ignore commands from unauthorized users

        text = (msg.get("text") or "").strip()
        if not text.startswith("/"):
            continue

        parts = text.split()
        cmd = parts[0].lower().split("@")[0]

        if cmd == "/buy" and len(parts) >= 3:
            symbol = parts[1].upper()
            if "/" not in symbol:
                symbol = f"{symbol}/USDT"
            try:
                entry = float(parts[2])
                qty = None
                if len(parts) == 4:
                    # /buy BTC/USDT 95000 0.05
                    qty = float(parts[3])
                    sl, tp = _compute_default_levels(symbol, entry)
                elif len(parts) == 5:
                    # Legacy 4-arg format without qty: /buy BTC/USDT 95000 92000 99000
                    sl, tp = float(parts[3]), float(parts[4])
                elif len(parts) >= 6:
                    # Full format with qty: /buy BTC/USDT 95000 0.05 92000 99000
                    qty = float(parts[3])
                    sl, tp = float(parts[4]), float(parts[5])
                else:
                    sl, tp = _compute_default_levels(symbol, entry)

                positions[symbol] = {
                    "entry_price": entry,
                    "qty": qty,
                    "stop_loss": sl,
                    "take_profit": tp,
                    "opened_at": time.time(),
                }
                changed = True
                safe_sym = html.escape(symbol)
                qty_line = (
                    f"• <b>Quantity:</b> <code>{qty:g}</code> (<code>{format_usd_php(entry * qty, signed=False)}</code>)\n"
                    if qty
                    else ""
                )
                _reply_telegram(
                    f"✅ <b>Tracked BUY: {safe_sym}</b>\n"
                    f"• <b>Entry:</b> <code>{entry}</code>\n"
                    f"{qty_line}"
                    f"• <b>Stop Loss:</b> <code>{sl}</code>\n"
                    f"• <b>Take Profit:</b> <code>{tp}</code>"
                )
            except ValueError:
                _reply_telegram(
                    "⚠️ Usage: <code>/buy BTC/USDT 95000</code> or <code>/buy BTC/USDT 95000 0.05</code>"
                )

        elif cmd == "/sell" and len(parts) >= 2:
            symbol = parts[1].upper()
            if "/" not in symbol:
                symbol = f"{symbol}/USDT"

            if symbol in positions:
                pos = positions[symbol]
                entry = float(pos["entry_price"])
                held_qty = float(pos["qty"]) if pos.get("qty") is not None else None
                exit_price = None
                sell_qty = None

                if len(parts) >= 3:
                    try:
                        exit_price = float(parts[2])
                    except ValueError:
                        pass

                if len(parts) >= 4:
                    try:
                        sell_qty = float(parts[3])
                    except ValueError:
                        pass

                if exit_price is None:
                    try:
                        ohlcv = _fetch_ohlcv_with_fallback(symbol, timeframe="15m", limit=3)
                        exit_price = float(ohlcv[-1][4])
                    except Exception:
                        exit_price = entry

                # Determine full vs. partial sell
                is_partial = (
                        held_qty is not None
                        and sell_qty is not None
                        and 0 < sell_qty < held_qty
                )

                closed_qty = sell_qty if is_partial else held_qty

                gross_pnl_pct = round(((exit_price - entry) / entry) * 100.0, 2) if entry > 0 else 0.0
                gross_pnl_usd = round((exit_price - entry) * closed_qty, 2) if (
                        closed_qty is not None and closed_qty > 0
                ) else None

                round_trip_fee_pct = settings.spot_fee_pct * 2.0
                pnl_pct = round(gross_pnl_pct - round_trip_fee_pct, 2)
                sign = "+" if pnl_pct >= 0 else ""

                pnl_usd = None
                if closed_qty is not None and closed_qty > 0:
                    fee_usd = (entry + exit_price) * closed_qty * (settings.spot_fee_pct / 100.0)
                    pnl_usd = round(((exit_price - entry) * closed_qty) - fee_usd, 2)

                if is_partial:
                    remaining = round(held_qty - sell_qty, 8)
                    pos["qty"] = remaining
                    positions[symbol] = pos
                    header = f"✂️ <b>Partial SELL: {html.escape(symbol)}</b> (Remaining: <code>{remaining:g}</code>)"
                else:
                    positions.pop(symbol)
                    header = f"🗑️ <b>Closed Position: {html.escape(symbol)}</b>"

                changed = True
                _append_closed_trade(
                    {
                        "asset": symbol,
                        "entry_price": entry,
                        "exit_price": exit_price,
                        "qty": closed_qty,
                        "pnl_pct": gross_pnl_pct,
                        "pnl_usd": gross_pnl_usd,
                        "closed_at": time.time(),
                    }
                )

                usd_part = f" (<code>{format_usd_php(pnl_usd, signed=True)}</code>)" if pnl_usd is not None else ""
                _reply_telegram(
                    f"{header}\n"
                    f"• <b>Entry:</b> <code>{entry}</code> → <b>Exit:</b> <code>{exit_price}</code>\n"
                    f"• <b>Realized PnL:</b> <code>{sign}{pnl_pct}%</code>{usd_part}"
                )

            else:
                _reply_telegram(f"⚠️ <code>{html.escape(symbol)}</code> is not in your open positions.")

        elif cmd == "/positions":
            _reply_telegram(_format_positions_summary(positions))

        elif cmd == "/status":
            _reply_telegram(_format_status_summary(positions))

        elif cmd in ("/help", "/start"):
            _reply_telegram(
                "🤖 <b>JC-TRADING-AI COMMANDS</b>\n\n"
                "🟢 <b>Track a New Position:</b>\n"
                "• <code>/buy SOL/USDT 185.50</code> — Auto ATR SL/TP (% PnL)\n"
                "• <code>/buy SOL/USDT 185.50 5.5</code> — With quantity ($ &amp; ₱ PnL)\n"
                "• <code>/buy BTC/USDT 94500 92000 99500</code> — Custom SL &amp; TP\n"
                "• <code>/buy SOL/USDT 185.50 5.5 182.80 190.00</code> — Qty + custom SL/TP\n\n"
                "🔴 <b>Close or Reduce a Position:</b>\n"
                "• <code>/sell SOL/USDT</code> — Close full position at live price\n"
                "• <code>/sell SOL/USDT 190.00</code> — Close full position at exact price\n"
                "• <code>/sell SOL/USDT 190.00 2.5</code> — Partial sell (locks profit, keeps rest)\n\n"
                "💼 <b>Portfolio &amp; Help:</b>\n"
                "• <code>/positions</code> — View live holdings, value &amp; PnL ($ / ₱)\n"
                "• <code>/help</code> — Show this command cheat sheet\n"
                "• <code>/status</code> — Check scanner heartbeat, watchlist &amp; auto-trade mode"
            )

    if max_update_id > last_offset:
        _set_last_offset(max_update_id)
    if changed:
        save_positions(positions)

    return positions

def evaluate_open_positions(positions: dict[str, dict]) -> list[IntradaySignal]:
    """Checks open holdings for Stop-Loss, Take-Profit, or 1h bearish trend breakdown."""
    positions = load_positions()
    if not positions:
        return []

    exit_signals: list[IntradaySignal] = []
    positions_modified = False

    for sym, pos in positions.items():
        try:
            ohlcv_15m = _fetch_ohlcv_with_fallback(sym, timeframe="15m", limit=50)
            ohlcv_1h = _fetch_ohlcv_with_fallback(sym, timeframe="1h", limit=50)

            cols = ["ts", "Open", "High", "Low", "Close", "Volume"]
            df_15m = pd.DataFrame(ohlcv_15m, columns=cols)
            df_1h = pd.DataFrame(ohlcv_1h, columns=cols)

            m15 = compute_indicators(df_15m, min_volume_ratio=0.0)
            h1 = compute_indicators(df_1h, min_volume_ratio=0.0)

            price = float(m15["close"])
            entry = float(pos["entry_price"])
            sl = float(pos["stop_loss"])
            tp = float(pos["take_profit"])
            risk_distance = abs(entry - sl)
            round_trip_fee_pct = settings.spot_fee_pct * 2.0
            breakeven_sl = round(entry * (1.0 + (round_trip_fee_pct / 100.0)), 6)

            if (
                    not pos.get("breakeven_locked")
                    and risk_distance > 0
                    and price >= (entry + risk_distance)
                    and sl < breakeven_sl
            ):
                pos["stop_loss"] = breakeven_sl
                pos["breakeven_locked"] = True
                positions[sym] = pos
                sl = breakeven_sl
                positions_modified = True
                _reply_telegram(
                    f"🔒 <b>Breakeven Lock Triggered: {html.escape(sym)}</b>\n"
                    f"• Price reached <code>{price}</code> (+1R milestone)\n"
                    f"• Stop-Loss moved up to <code>{breakeven_sl}</code> (covers {round_trip_fee_pct:.2f}% Spot fees)\n"
                    f"• Running risk-free toward TP: <code>{tp}</code>"
                )

            pnl_pct = ((price - entry) / entry) * 100.0
            sign = "+" if pnl_pct >= 0 else ""

            reason = None
            confidence = "HIGH"

            if price <= sl:
                reason = f"HOLDING EXIT: Stop-loss `{sl}` hit (PnL: {sign}{pnl_pct:.2f}% from `{entry}`)."
            elif price >= tp:
                reason = f"HOLDING EXIT: Take-profit `{tp}` reached (PnL: {sign}{pnl_pct:.2f}% from `{entry}`)."
            elif price < h1["ema_21"] and m15["ema_9"] < m15["ema_21"]:
                confidence = "MEDIUM"
                reason = (
                    f"HOLDING WARNING: 1h trend flipped bearish below EMA 21 (`{h1['ema_21']}`) "
                    f"with 15m bearish momentum (PnL: {sign}{pnl_pct:.2f}% from `{entry}`)."
                )

            if reason:
                exit_signals.append(
                    IntradaySignal(
                        asset=sym,
                        action="SELL",
                        confidence=confidence,
                        entry_price=price,
                        stop_loss=sl,
                        take_profit=tp,
                        reasoning=reason,
                    )
                )
        except Exception as exc:
            print(f"[Portfolio Check Error] {sym}: {exc}")

    if positions_modified:
        save_positions(positions)

    return exit_signals
