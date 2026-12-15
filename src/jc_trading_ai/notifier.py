from functools import lru_cache
import html
import time
from urllib.parse import quote
import ccxt
import requests
from jc_trading_ai.config import settings
from jc_trading_ai.schemas import IntradaySignal
from jc_trading_ai.fetchers import format_usd_php

_last_alerted: dict[str, float] = {}

def _upstash_enabled() -> bool:
    return bool(settings.upstash_redis_rest_url and settings.upstash_redis_rest_token)

def _upstash_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.upstash_redis_rest_token}"}

def _cooldown_key(asset: str) -> str:
    return f"cooldown:{asset}"

@lru_cache(maxsize=1)
def _get_kraken_pairs() -> frozenset[str]:
    try:
        exchange = ccxt.kraken({"enableRateLimit": True})
        markets = exchange.load_markets()
        return frozenset(sym.upper() for sym in markets if sym.endswith(("/USDT", "/USD")))
    except Exception:
        return frozenset()

def build_tradingview_url(asset: str, interval: str = "15") -> str:
    """Builds a direct TradingView 15m chart URL, mapping /USDT to /USD on Kraken when needed."""
    clean_symbol = asset.strip().upper()
    preferred_exchange = settings.tradingview_crypto_exchange.upper()

    if preferred_exchange == "KRAKEN":
        kraken_pairs = _get_kraken_pairs()
        if kraken_pairs and clean_symbol not in kraken_pairs and clean_symbol.endswith("/USDT"):
            usd_alt = clean_symbol.replace("/USDT", "/USD")
            if usd_alt in kraken_pairs:
                clean_symbol = usd_alt
            else:
                preferred_exchange = "COINBASE"

    clean_pair = clean_symbol.replace("/", "")
    tv_symbol = f"{preferred_exchange}:{clean_pair}"
    host = "www." + "tradingview.com"
    path = "/chart/"
    query = f"?symbol={quote(tv_symbol, safe=':')}&interval={interval}"
    return f"https://{host}{path}{query}"

def _calculate_position_size_line(signal: IntradaySignal) -> str:
    if settings.account_balance is None or settings.account_balance <= 0:
        return ""
    if signal.reasoning.startswith("HOLDING "):
        return ""

    stop_distance = abs(signal.entry_price - signal.stop_loss)
    if stop_distance <= 0 or signal.entry_price <= 0:
        return ""

    risk_usdt = settings.account_balance * (settings.risk_per_trade_pct / 100.0)
    coin_qty = risk_usdt / stop_distance
    notional_usdt = coin_qty * signal.entry_price
    base_coin = html.escape(signal.asset.split("/")[0])

    max_notional = settings.account_balance
    if settings.auto_trade_enabled and settings.max_trade_usdt > 0:
        max_notional = min(max_notional, settings.max_trade_usdt)

    if notional_usdt > max_notional:
        notional_usdt = max_notional
        coin_qty = notional_usdt / signal.entry_price
        actual_risk = coin_qty * stop_distance
        return (
            f"• <b>Size ({settings.risk_per_trade_pct}% max, capped):</b> "
            f"<code>{coin_qty:.4f} {base_coin}</code> "
            f"(<code>{format_usd_php(notional_usdt, signed=False)}</code> | "
            f"Risk <code>{format_usd_php(actual_risk, signed=False)}</code>)\n"
        )

    return (
        f"• <b>Size ({settings.risk_per_trade_pct}% risk = <code>{format_usd_php(risk_usdt, signed=False)}</code>):</b> "
        f"<code>{coin_qty:.4f} {base_coin}</code> (<code>{format_usd_php(notional_usdt, signed=False)}</code>)\n"
    )

def _format_execution_status_line(execution_result: dict | None) -> str:
    if not execution_result:
        return ""

    mode = execution_result.get("mode", "")
    if mode == "DRY_RUN":
        return (
            f"• <b>Coins.ph Auto-Trade (DRY-RUN):</b> Simulated BUY "
            f"<code>{execution_result.get('qty')}</code> (<code>${execution_result.get('usdt')}</code>)\n"
        )
    if mode == "LIVE":
        return (
            f"• <b>Coins.ph Auto-Trade (LIVE):</b> Filled BUY "
            f"<code>{execution_result.get('qty')}</code> @ <code>{execution_result.get('entry_price')}</code>\n"
        )
    if mode == "DRY_RUN_EXIT":
        return "• <b>Coins.ph Auto-Exit (DRY-RUN):</b> Simulated market exit\n"
    if mode == "LIVE_EXIT":
        pnl = execution_result.get("pnl_pct", 0.0)
        sign = "+" if float(pnl) >= 0 else ""
        return (
            f"• <b>Coins.ph Auto-Exit (LIVE):</b> Sold @ <code>{execution_result.get('exit_price')}</code> "
            f"(<code>{sign}{pnl}%</code>)\n"
        )
    return ""

def format_alert_message(signal: IntradaySignal, execution_result: dict | None = None) -> str:
    emoji = "🟢" if signal.action == "BUY" else "🔴"
    risk = abs(signal.entry_price - signal.stop_loss)
    reward = abs(signal.take_profit - signal.entry_price)
    rr_ratio = round(reward / risk, 2) if risk > 0 else 0.0

    template = settings.alert_template.replace("\\n", "\n")

    return template.format(
        emoji=emoji,
        action=html.escape(signal.action),
        asset=html.escape(signal.asset),
        confidence=html.escape(signal.confidence),
        entry_price=signal.entry_price,
        stop_loss=signal.stop_loss,
        take_profit=signal.take_profit,
        rr_ratio=rr_ratio,
        position_size=_calculate_position_size_line(signal),
        execution_status=_format_execution_status_line(execution_result),
        reasoning=html.escape(signal.reasoning),
        chart_url=build_tradingview_url(signal.asset),
    )


def is_on_cooldown(asset: str) -> bool:
    if _upstash_enabled():
        try:
            key = quote(_cooldown_key(asset), safe="")
            url = f"{settings.upstash_redis_rest_url.rstrip('/')}/get/{key}"
            resp = requests.get(url, headers=_upstash_headers(), timeout=5)
            resp.raise_for_status()
            return resp.json().get("result") is not None
        except Exception as exc:
            print(f"[Upstash Warning] GET failed for {asset}, falling back to memory: {exc}")

    last_ts = _last_alerted.get(asset)
    if last_ts is None:
        return False
    elapsed_minutes = (time.time() - last_ts) / 60
    return elapsed_minutes < settings.alert_cooldown_minutes

def _record_cooldown(asset: str) -> None:
    _last_alerted[asset] = time.time()
    if _upstash_enabled():
        try:
            key = quote(_cooldown_key(asset), safe="")
            ttl_seconds = int(settings.alert_cooldown_minutes * 60)
            url = f"{settings.upstash_redis_rest_url.rstrip('/')}/set/{key}/1?EX={ttl_seconds}"
            resp = requests.get(url, headers=_upstash_headers(), timeout=5)
            resp.raise_for_status()
        except Exception as exc:
            print(f"[Upstash Warning] SET failed for {asset}: {exc}")

def send_telegram_alert(
    signal: IntradaySignal,
    bypass_cooldown: bool = False,
    execution_result: dict | None = None,
) -> bool:
    if not bypass_cooldown and is_on_cooldown(signal.asset):
        print(f"Skipping {signal.asset} (cooldown active).")
        return False

    msg = format_alert_message(signal, execution_result=execution_result)
    url = "https://" + "api.telegram.org" + "/bot" + settings.telegram_bot_token + "/sendMessage"
    resp = requests.post(
        url,
        json={
            "chat_id": settings.telegram_chat_id,
            "text": msg,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        timeout=10,
    )
    if not resp.ok:
        raise RuntimeError(f"Telegram API error ({resp.status_code}): {resp.text}")
    if not bypass_cooldown:
        _record_cooldown(signal.asset)
    print(f"Sent Telegram alert for {signal.asset}")
    return True
