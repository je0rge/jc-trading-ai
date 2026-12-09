import time
import ccxt
from jc_trading_ai.config import settings
from jc_trading_ai.portfolio import _append_closed_trade, load_positions, save_positions
from jc_trading_ai.schemas import IntradaySignal

def _get_coinsph_client() -> ccxt.Exchange:
    if not settings.coinsph_api_key or not settings.coinsph_api_secret:
        raise RuntimeError("COINSPH_API_KEY and COINSPH_API_SECRET must be set.")
    exchange = ccxt.coinsph(
        {
            "apiKey": settings.coinsph_api_key,
            "secret": settings.coinsph_api_secret,
            "enableRateLimit": True,
        }
    )
    exchange.has["fetchCurrencies"] = False
    return exchange

def calculate_order_usdt(signal: IntradaySignal, free_usdt: float) -> float:
    """Computes safe USDT order size bounded by 1R risk, MAX_TRADE_USDT, and available balance."""
    target_usdt = settings.max_trade_usdt
    if settings.account_balance and settings.account_balance > 0:
        stop_dist = abs(signal.entry_price - signal.stop_loss)
        if stop_dist > 0 and signal.entry_price > 0:
            risk_usdt = settings.account_balance * (settings.risk_per_trade_pct / 100.0)
            r_notional = (risk_usdt / stop_dist) * signal.entry_price
            target_usdt = min(target_usdt, r_notional)

    return round(min(target_usdt, free_usdt * 0.98), 2)

def sync_filled_tp_orders() -> list[dict]:
    """Checks resting TP limit orders on Coins.ph; logs realized PnL and closes filled positions."""
    if not settings.auto_trade_enabled or settings.auto_trade_dry_run:
        return []

    positions = load_positions()
    if not positions:
        return []

    exchange = None
    closed_events: list[dict] = []
    changed = False

    for symbol, pos in list(positions.items()):
        if not pos.get("auto_executed") or pos.get("dry_run"):
            continue
        tp_order_id = pos.get("tp_order_id")
        if not tp_order_id:
            continue

        if exchange is None:
            exchange = _get_coinsph_client()

        try:
            order = exchange.fetch_order(tp_order_id, symbol)
        except Exception as exc:
            print(f"[Executor Warning] Could not fetch TP order {tp_order_id} for {symbol}: {exc}")
            continue

        status = str(order.get("status") or "").lower()
        if status == "closed":
            entry = float(pos["entry_price"])
            qty = float(order.get("filled") or pos.get("qty") or 0.0)
            exit_price = float(order.get("average") or order.get("price") or pos["take_profit"])
            pnl_pct = round(((exit_price - entry) / entry) * 100.0, 2) if entry > 0 else 0.0
            pnl_usd = round((exit_price - entry) * qty, 2) if qty > 0 else None

            _append_closed_trade(
                {
                    "asset": symbol,
                    "entry_price": entry,
                    "exit_price": exit_price,
                    "qty": qty if qty > 0 else None,
                    "pnl_pct": pnl_pct,
                    "pnl_usd": pnl_usd,
                    "closed_at": time.time(),
                }
            )
            positions.pop(symbol, None)
            changed = True
            closed_events.append(
                {
                    "asset": symbol,
                    "entry_price": entry,
                    "exit_price": exit_price,
                    "qty": qty,
                    "pnl_pct": pnl_pct,
                    "pnl_usd": pnl_usd,
                }
            )
            print(f"[Executor TP FILLED] {symbol} closed @ {exit_price} (+{pnl_pct}%)")

    if changed:
        save_positions(positions)

    return closed_events

def execute_spot_exit(signal: IntradaySignal) -> dict | None:
    """Cancels resting TP limit order and market-sells remaining coins on HOLDING EXIT."""
    positions = load_positions()
    pos = positions.get(signal.asset)
    if not pos or not pos.get("auto_executed"):
        return None

    entry = float(pos["entry_price"])
    if settings.auto_trade_dry_run:
        positions.pop(signal.asset, None)
        save_positions(positions)
        return {"mode": "DRY_RUN_EXIT", "asset": signal.asset}

    exchange = _get_coinsph_client()
    tp_order_id = pos.get("tp_order_id")
    if tp_order_id:
        try:
            exchange.cancel_order(tp_order_id, signal.asset)
        except Exception as exc:
            print(f"[Executor Warning] Cancel TP order failed for {signal.asset}: {exc}")

    base_coin = signal.asset.split("/")[0]
    balance = exchange.fetch_balance()
    free_coins = float(balance.get(base_coin, {}).get("free", 0.0))
    tracked_qty = float(pos.get("qty") or 0.0)
    target_sell_qty = min(free_coins, tracked_qty) if tracked_qty > 0 else free_coins

    exit_price = signal.entry_price
    if target_sell_qty > 0:
        sell_qty = float(exchange.amount_to_precision(signal.asset, target_sell_qty))
        if sell_qty > 0:
            sell_order = exchange.create_market_sell_order(signal.asset, sell_qty)
            exit_price = float(sell_order.get("average") or sell_order.get("price") or exit_price)

    pnl_pct = round(((exit_price - entry) / entry) * 100.0, 2) if entry > 0 else 0.0
    _append_closed_trade(
        {
            "asset": signal.asset,
            "entry_price": entry,
            "exit_price": exit_price,
            "pnl_pct": pnl_pct,
            "closed_at": time.time(),
        }
    )
    positions.pop(signal.asset, None)
    save_positions(positions)
    return {"mode": "LIVE_EXIT", "asset": signal.asset, "exit_price": exit_price, "pnl_pct": pnl_pct}

def execute_spot_signal(signal: IntradaySignal) -> dict | None:
    """Auto-executes HIGH-confidence BUY signals on Coins.ph Spot with strict safety caps."""
    if not settings.auto_trade_enabled:
        return None
    if signal.action == "SELL" and signal.reasoning.startswith("HOLDING EXIT"):
        return execute_spot_exit(signal)
    if signal.action != "BUY" or signal.confidence != "HIGH":
        return None
    if signal.reasoning.startswith("HOLDING "):
        return None

    gross_tp_pct = ((signal.take_profit - signal.entry_price) / signal.entry_price) * 100.0
    round_trip_fee_pct = settings.spot_fee_pct * 2.0
    net_tp_pct = gross_tp_pct - round_trip_fee_pct
    if net_tp_pct < 0.30:
        print(
            f"[Executor] Skipping {signal.asset}: expected TP +{gross_tp_pct:.2f}% "
            f"leaves only +{net_tp_pct:.2f}% after {round_trip_fee_pct:.2f}% round-trip fees."
        )
        return None

    positions = load_positions()
    if signal.asset in positions:
        print(f"[Executor] Skipping {signal.asset}: already in open positions.")
        return None
    if len(positions) >= settings.max_open_positions:
        print(f"[Executor] Skipping {signal.asset}: max_open_positions ({settings.max_open_positions}) reached.")
        return None

    if settings.auto_trade_dry_run:
        order_usdt = calculate_order_usdt(signal, settings.max_trade_usdt * 2)
        qty = round(order_usdt / signal.entry_price, 6)
        positions[signal.asset] = {
            "entry_price": signal.entry_price,
            "qty": qty,
            "stop_loss": signal.stop_loss,
            "take_profit": signal.take_profit,
            "opened_at": time.time(),
            "auto_executed": True,
            "dry_run": True,
        }
        save_positions(positions)
        print(
            f"[Executor DRY-RUN] Simulated BUY {qty} {signal.asset} (~${order_usdt}) | SL={signal.stop_loss} TP={signal.take_profit}")
        return {"mode": "DRY_RUN", "asset": signal.asset, "qty": qty, "usdt": order_usdt}

    exchange = _get_coinsph_client()
    markets = exchange.load_markets()
    if signal.asset not in markets:
        print(f"[Executor] {signal.asset} not available on Coins.ph Spot.")
        return None

    market_info = markets[signal.asset]
    min_cost = float((market_info.get("limits", {}).get("cost") or {}).get("min") or 5.0)
    min_amount = float((market_info.get("limits", {}).get("amount") or {}).get("min") or 0.0)

    balance = exchange.fetch_balance()
    free_usdt = float(balance.get("USDT", {}).get("free", 0.0))
    order_usdt = calculate_order_usdt(signal, free_usdt)
    if order_usdt < max(5.0, min_cost):
        print(f"[Executor] Order ${order_usdt:.2f} below minimum (${max(5.0, min_cost):.2f}) for {signal.asset}.")
        return None

    qty = float(exchange.amount_to_precision(signal.asset, order_usdt / signal.entry_price))
    if qty <= 0 or (min_amount > 0 and qty < min_amount):
        print(f"[Executor] Computed qty {qty} below minimum amount {min_amount} for {signal.asset}.")
        return None

    buy_order = exchange.create_market_buy_order(signal.asset, qty)
    filled_price = float(buy_order.get("average") or buy_order.get("price") or signal.entry_price)
    filled_qty = float(buy_order.get("filled") or qty)

    # Fetch actual post-fee wallet balance so the resting TP sell order never fails from taker-fee deduction
    base_coin = signal.asset.split("/")[0]
    post_balance = exchange.fetch_balance()
    actual_free_coins = float(post_balance.get(base_coin, {}).get("free", 0.0))
    sellable_qty = min(actual_free_coins, filled_qty) if actual_free_coins > 0 else filled_qty
    sellable_qty = float(exchange.amount_to_precision(signal.asset, sellable_qty))

    tp_price = float(exchange.price_to_precision(signal.asset, signal.take_profit))
    tp_order_id = None
    if sellable_qty > 0:
        try:
            tp_order = exchange.create_limit_sell_order(signal.asset, sellable_qty, tp_price)
            tp_order_id = tp_order.get("id")
        except Exception as exc:
            print(f"[Executor Warning] Buy filled, but resting TP limit order failed: {exc}")

    positions[signal.asset] = {
        "entry_price": filled_price,
        "qty": sellable_qty,
        "stop_loss": signal.stop_loss,
        "take_profit": tp_price,
        "tp_order_id": tp_order_id,
        "opened_at": time.time(),
        "auto_executed": True,
    }
    save_positions(positions)
    print(f"[Executor LIVE] Bought {sellable_qty} {signal.asset} @ {filled_price} | TP limit @ {tp_price}")
    return {"mode": "LIVE", "asset": signal.asset, "qty": sellable_qty, "entry_price": filled_price}

def check_coinsph_connection() -> dict:
    """Verifies Coins.ph API credentials, IP whitelist access, free USDT balance, and watchlist pair availability."""
    print("Checking Coins.ph Spot API connection...")
    print(
        f"Config: AUTO_TRADE_ENABLED={settings.auto_trade_enabled} | "
        f"AUTO_TRADE_DRY_RUN={settings.auto_trade_dry_run} | "
        f"MAX_TRADE_USDT=${settings.max_trade_usdt}"
    )

    try:
        exchange = _get_coinsph_client()
        markets = exchange.load_markets()
        balance = exchange.fetch_balance()
    except Exception as exc:
        print(f"[Coins.ph Connection FAILED] {exc}")
        print(
            "Tip: Verify COINSPH_API_KEY and COINSPH_API_SECRET, and ensure your current public IP "
            "is whitelisted in Coins.ph API Management."
        )
        raise

    free_balances = balance.get("free", {}) or {}
    free_usdt = float(free_balances.get("USDT", 0.0) or 0.0)
    non_zero = {
        coin: round(float(amt), 6)
        for coin, amt in free_balances.items()
        if amt is not None and float(amt) > 0
    }

    supported = [sym for sym in settings.crypto_symbols if sym in markets]
    unsupported = [sym for sym in settings.crypto_symbols if sym not in markets]

    print("[Coins.ph Connection OK]")
    print(f"• Free USDT Balance: ${free_usdt:,.2f}")
    print(f"• Non-Zero Free Balances: {non_zero if non_zero else 'None'}")
    print(f"• Watchlist Pairs Supported on Coins.ph: {supported}")
    if unsupported:
        print(f"• Watchlist Pairs NOT on Coins.ph Spot: {unsupported}")

    return {
        "ok": True,
        "free_usdt": free_usdt,
        "balances": non_zero,
        "supported_pairs": supported,
        "unsupported_pairs": unsupported,
    }
