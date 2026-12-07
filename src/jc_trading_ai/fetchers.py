import ccxt
import pandas as pd
from jc_trading_ai.config import settings
from jc_trading_ai.indicators import compute_indicators
import time
import requests

_cached_php_rate: tuple[float, float] | None = None  # (rate, fetched_at)

EXCHANGE_PRIORITY = ("kraken", "coinbase", "bybit")

EXCLUDED_BASE_ASSETS = {"USDC", "USDT", "DAI", "FDUSD", "TUSD", "USDE", "PYUSD", "EUR", "GBP"}

def _fetch_ohlcv_with_fallback(symbol: str, timeframe: str, limit: int = 100) -> list:
    last_error: Exception | None = None
    candidates = [symbol]
    if symbol.endswith("/USDT"):
        candidates.append(symbol.replace("/USDT", "/USD"))

    for exchange_id in EXCHANGE_PRIORITY:
        try:
            exchange_cls = getattr(ccxt, exchange_id)
            exchange = exchange_cls({"enableRateLimit": True})
            for sym in candidates:
                try:
                    return exchange.fetch_ohlcv(sym, timeframe=timeframe, limit=limit)
                except Exception as exc:
                    last_error = exc
                    continue
        except Exception as exc:
            last_error = exc
            continue

    raise RuntimeError(f"All exchanges failed for {symbol} ({timeframe}): {last_error}")

def fetch_top_volume_usdt_pairs(limit: int = 15) -> list[str]:
    """Fetches top N liquid /USDT spot pairs by 24h quote volume in a single API call."""
    if limit <= 0:
        return []

    for exchange_id in EXCHANGE_PRIORITY:
        try:
            exchange_cls = getattr(ccxt, exchange_id)
            exchange = exchange_cls({"enableRateLimit": True})
            tickers = exchange.fetch_tickers()

            ranked: list[tuple[str, float]] = []
            for sym, data in tickers.items():
                if not sym.endswith("/USDT"):
                    continue
                base = sym.split("/")[0].upper()
                if base in EXCLUDED_BASE_ASSETS:
                    continue
                quote_vol = data.get("quoteVolume")
                if quote_vol is None and data.get("baseVolume") and data.get("last"):
                    quote_vol = float(data["baseVolume"]) * float(data["last"])
                if quote_vol and float(quote_vol) > 0:
                    ranked.append((sym, float(quote_vol)))

            ranked.sort(key=lambda x: x[1], reverse=True)
            return [sym for sym, _ in ranked[:limit]]
        except Exception as exc:
            print(f"[Screener Warning] {exchange_id} fetch_tickers failed: {exc}")
            continue

    return []

def get_crypto_scan_universe() -> list[str]:
    """Combines pinned CRYPTO_WATCHLIST with top N volume pairs while preserving order."""
    pinned = settings.crypto_symbols
    top_pairs = fetch_top_volume_usdt_pairs(limit=settings.top_crypto_volume_limit)

    seen = set()
    universe: list[str] = []
    for sym in pinned + top_pairs:
        clean = sym.strip().upper()
        if clean and clean not in seen:
            seen.add(clean)
            universe.append(clean)
    return universe

def fetch_crypto_setup(symbol: str) -> dict | None:
    ohlcv_15m = _fetch_ohlcv_with_fallback(symbol, timeframe="15m", limit=100)
    ohlcv_1h = _fetch_ohlcv_with_fallback(symbol, timeframe="1h", limit=100)

    cols = ["ts", "Open", "High", "Low", "Close", "Volume"]
    df_15m = pd.DataFrame(ohlcv_15m, columns=cols)
    df_1h = pd.DataFrame(ohlcv_1h, columns=cols)

    m15 = compute_indicators(df_15m)
    if not m15["triggered"]:
        return None

    h1 = compute_indicators(df_1h)
    return {"asset": symbol, "type": "CRYPTO", "15m": m15, "1h": h1}

def get_usdt_php_rate() -> float:
    """Fetches live USDT/PHP rate from Coins.ph Spot, falling back to public FX API or config default."""
    global _cached_php_rate
    now = time.time()
    if _cached_php_rate is not None and (now - _cached_php_rate[1]) < 900:
        return _cached_php_rate[0]

    # 1. Try Coins.ph live USDT/PHP ticker
    try:
        coins = ccxt.coinsph({"enableRateLimit": True})
        ticker = coins.fetch_ticker("USDT/PHP")
        last = float(ticker.get("last") or 0.0)
        if last > 0:
            _cached_php_rate = (last, now)
            return last
    except Exception:
        pass

    # 2. Fallback to free FX API (Frankfurter)
    try:
        resp = requests.get("https://frankfurter.app", timeout=5)
        resp.raise_for_status()
        rate = float(resp.json().get("rates", {}).get("PHP") or 0.0)
        if rate > 0:
            _cached_php_rate = (rate, now)
            return rate
    except Exception:
        pass

    return settings.usd_php_fallback_rate

def format_usd_php(amount_usd: float, signed: bool = True) -> str:
    """Formats a USDT/USD dollar value alongside its PHP equivalent (e.g. '+$25.00 / +₱1,450.00')."""
    rate = get_usdt_php_rate()
    amount_php = amount_usd * rate
    if signed:
        sign = "+" if amount_usd >= 0 else "-"
        return f"{sign}${abs(amount_usd):,.2f} / {sign}₱{abs(amount_php):,.2f}"
    return f"${amount_usd:,.2f} / ₱{amount_php:,.2f}"
