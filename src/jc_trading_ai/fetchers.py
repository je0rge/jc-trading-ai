import ccxt
import pandas as pd
from jc_trading_ai.config import settings
from jc_trading_ai.indicators import compute_indicators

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
