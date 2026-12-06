import html
import json
import time
from pathlib import Path
from urllib.parse import quote
import pandas as pd
import requests
from jc_trading_ai.config import settings
from jc_trading_ai.fetchers import _fetch_ohlcv_with_fallback
from jc_trading_ai.indicators import compute_indicators
from jc_trading_ai.notifier import send_telegram_alert
from jc_trading_ai.schemas import IntradaySignal

_LOCAL_PORTFOLIO_FILE = Path(".jc_portfolio.json")
_REDIS_PORTFOLIO_KEY = "jc:portfolio:positions"
_REDIS_OFFSET_KEY = "jc:telegram:last_update_id"
_in_memory_offset: int = 0
_REDIS_HISTORY_KEY = "jc:portfolio:closed_history"
_REDIS_HEARTBEAT_KEY = "jc:system:last_heartbeat"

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
    global _in_memory_offset
    if _upstash_enabled():
        try:
            raw = _redis_get(_REDIS_OFFSET_KEY)
            return int(raw) if raw is not None else 0
        except Exception:
            pass
    return _in_memory_offset

def _set_last_offset(offset: int) -> None:
    global _in_memory_offset
    _in_memory_offset = offset
    if _upstash_enabled():
        try:
            _redis_set(_REDIS_OFFSET_KEY, str(offset))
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
            return round(entry - 1.5 * atr, 4), round(entry + 2.5 * atr, 4)
    except Exception:
        pass
    return round(entry * 0.97, 4), round(entry * 1.05, 4)

def _format_positions_summary(positions: dict[str, dict]) -> str:
    if not positions:
        return "📭 <b>Open Positions:</b> None\nSend <code>/buy BTC/USDT 95000</code> to track a position."

    lines = ["💼 <b>OPEN POSITIONS</b>\n"]
    for sym, pos in positions.items():
        safe_sym = html.escape(sym)
        entry = float(pos["entry_price"])
        try:
            ohlcv = _fetch_ohlcv_with_fallback(sym, timeframe="15m", limit=5)
            curr_price = float(ohlcv[-1][4])
            pnl_pct = ((curr_price - entry) / entry) * 100.0
            sign = "+" if pnl_pct >= 0 else ""
            icon = "🟢" if pnl_pct >= 0 else "🔴"
            lines.append(
                f"{icon} <b>{safe_sym}</b> | Entry: <code>{entry}</code> | Now: <code>{curr_price}</code> ({sign}{pnl_pct:.2f}%)\n"
                f"   SL: <code>{pos['stop_loss']}</code> | TP: <code>{pos['take_profit']}</code>"
            )
        except Exception:
            lines.append(
                f"⚪ <b>{safe_sym}</b> | Entry: <code>{entry}</code> | SL: <code>{pos['stop_loss']}</code> | TP: <code>{pos['take_profit']}</code>"
            )
    return "\n".join(lines)

def sync_telegram_commands() -> dict[str, dict]:
    """Polls Telegram getUpdates for /buy, /sell, and /positions commands."""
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
                if len(parts) >= 5:
                    sl, tp = float(parts[3]), float(parts[4])
                else:
                    sl, tp = _compute_default_levels(symbol, entry)

                positions[symbol] = {
                    "entry_price": entry,
                    "stop_loss": sl,
                    "take_profit": tp,
                    "opened_at": time.time(),
                }
                changed = True
                _reply_telegram(
                    f"✅ *Tracked BUY: {symbol}*\n"
                    f"• *Entry:* `{entry}`\n"
                    f"• *Stop Loss:* `{sl}`\n"
                    f"• *Take Profit:* `{tp}`"
                )
            except ValueError:
                _reply_telegram("⚠️ Usage: `/buy BTC/USDT 95000` or `/buy BTC/USDT 95000 92500 99000`")

        elif cmd == "/sell" and len(parts) >= 2:
            symbol = parts[1].upper()
            if "/" not in symbol:
                symbol = f"{symbol}/USDT"
            if symbol in positions:
                pos = positions.pop(symbol)
                changed = True
                entry = float(pos["entry_price"])
                exit_price = None
                if len(parts) >= 3:
                    try:
                        exit_price = float(parts[2])
                    except ValueError:
                        pass
                if exit_price is None:
                    try:
                        ohlcv = _fetch_ohlcv_with_fallback(symbol, timeframe="15m", limit=3)
                        exit_price = float(ohlcv[-1][4])
                    except Exception:
                        exit_price = entry
                pnl_pct = round(((exit_price - entry) / entry) * 100.0, 2)
                sign = "+" if pnl_pct >= 0 else ""
                _append_closed_trade(
                    {
                        "asset": symbol,
                        "entry_price": entry,
                        "exit_price": exit_price,
                        "pnl_pct": pnl_pct,
                        "closed_at": time.time(),
                    }
                )
                _reply_telegram(
                    f"🗑️ *Closed Position: {symbol}*\n"
                    f"• *Entry:* `{entry}` → *Exit:* `{exit_price}`\n"
                    f"• *Realized PnL:* `{sign}{pnl_pct}%`"
                )
            else:
                _reply_telegram(f"⚠️ `{symbol}` is not in your open positions.")

        elif cmd == "/positions":
            _reply_telegram(_format_positions_summary(positions))

    if max_update_id > last_offset:
        _set_last_offset(max_update_id)
    if changed:
        save_positions(positions)

    return positions

def evaluate_open_positions(positions: dict[str, dict]) -> list[IntradaySignal]:
    """Checks open holdings for Stop-Loss, Take-Profit, or 1h bearish trend breakdown."""
    exit_signals: list[IntradaySignal] = []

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

    return exit_signals
