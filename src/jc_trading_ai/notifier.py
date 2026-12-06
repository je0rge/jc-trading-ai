import time
from urllib.parse import quote
import requests
from jc_trading_ai.config import settings
from jc_trading_ai.schemas import IntradaySignal
from functools import lru_cache
import ccxt

_last_alerted: dict[str, float] = {}

@lru_cache(maxsize=1)
def _get_kraken_usdt_pairs() -> frozenset[str]:
    try:
        exchange = ccxt.kraken({"enableRateLimit": True})
        markets = exchange.load_markets()
        return frozenset(sym.upper() for sym in markets if sym.endswith("/USDT"))
    except Exception:
        return frozenset()

def build_tradingview_url(asset: str, interval: str = "15") -> str:
    """Builds a direct TradingView 15m chart URL, falling back to BYBIT for non-Kraken pairs."""
    clean_symbol = asset.strip().upper()
    clean_pair = clean_symbol.replace("/", "")

    preferred_exchange = settings.tradingview_crypto_exchange.upper()
    if preferred_exchange == "KRAKEN":
        kraken_pairs = _get_kraken_usdt_pairs()
        # If Kraken markets loaded and this pair isn't listed on Kraken, use BYBIT on TradingView
        if kraken_pairs and clean_symbol not in kraken_pairs:
            preferred_exchange = "BYBIT"

    tv_symbol = f"{preferred_exchange}:{clean_pair}"
    host = "www." + "tradingview.com"
    path = "/chart/"
    query = f"?symbol={quote(tv_symbol, safe=':')}&interval={interval}"
    return f"https://{host}{path}{query}"

def _upstash_enabled() -> bool:
    return bool(settings.upstash_redis_rest_url and settings.upstash_redis_rest_token)

def _upstash_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.upstash_redis_rest_token}"}

def _cooldown_key(asset: str) -> str:
    return f"cooldown:{asset}"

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

    # Cap notional to 100% of account balance for spot safety
    if notional_usdt > settings.account_balance:
        notional_usdt = settings.account_balance
        coin_qty = notional_usdt / signal.entry_price
        actual_risk = coin_qty * stop_distance
        base_coin = signal.asset.split("/")[0]
        return (
            f"• *Size ({settings.risk_per_trade_pct}% max, capped):* "
            f"`{coin_qty:.4f} {base_coin}` (`${notional_usdt:,.2f}` | Risk `${actual_risk:,.2f}`)\n"
        )

    base_coin = signal.asset.split("/")[0]
    return (
        f"• *Size ({settings.risk_per_trade_pct}% risk = `${risk_usdt:,.2f}`):* "
        f"`{coin_qty:.4f} {base_coin}` (`${notional_usdt:,.2f}`)\n"
    )

def format_alert_message(signal: IntradaySignal) -> str:
    emoji = "🟢" if signal.action == "BUY" else "🔴"
    risk = abs(signal.entry_price - signal.stop_loss)
    reward = abs(signal.take_profit - signal.entry_price)
    rr_ratio = round(reward / risk, 2) if risk > 0 else 0.0

    # Support escaped \n if defined in a single-line .env variable
    template = settings.alert_template.replace("\\n", "\n")

    return template.format(
        emoji=emoji,
        action=signal.action,
        asset=signal.asset,
        confidence=signal.confidence,
        entry_price=signal.entry_price,
        stop_loss=signal.stop_loss,
        take_profit=signal.take_profit,
        rr_ratio=rr_ratio,
        position_size=_calculate_position_size_line(signal),
        reasoning=signal.reasoning,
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

def send_telegram_alert(signal: IntradaySignal, bypass_cooldown: bool = False) -> bool:
    if not bypass_cooldown and is_on_cooldown(signal.asset):
        print(f"Skipping {signal.asset} (cooldown active).")
        return False

    msg = format_alert_message(signal)
    url = "https://" + "api.telegram.org" + "/bot" + settings.telegram_bot_token + "/sendMessage"
    resp = requests.post(
        url,
        json={
            "chat_id": settings.telegram_chat_id,
            "text": msg,
            "parse_mode": "Markdown",
            "disable_web_page_preview": True,
        },
        timeout=10,
    )
    resp.raise_for_status()
    if not bypass_cooldown:
        _record_cooldown(signal.asset)
    print(f"Sent Telegram alert for {signal.asset}")
    return True
