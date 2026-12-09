from unittest.mock import MagicMock
from jc_trading_ai import executor
from jc_trading_ai.config import settings
from jc_trading_ai.schemas import IntradaySignal

def _sample_buy_signal(
    asset: str = "SOL/USDT",
    confidence: str = "HIGH",
    entry: float = 200.0,
    sl: float = 197.0,
    tp: float = 205.0,
) -> IntradaySignal:
    return IntradaySignal(
        asset=asset,
        action="BUY",
        confidence=confidence,
        entry_price=entry,
        stop_loss=sl,
        take_profit=tp,
        reasoning="15m bullish EMA crossover confirmed above 1h EMA 21.",
    )

def test_executor_skips_when_disabled_or_not_high_confidence(mocker):
    mocker.patch.object(settings, "auto_trade_enabled", False)
    assert executor.execute_spot_signal(_sample_buy_signal()) is None

    mocker.patch.object(settings, "auto_trade_enabled", True)
    mocker.patch.object(settings, "auto_trade_dry_run", True)
    assert executor.execute_spot_signal(_sample_buy_signal(confidence="MEDIUM")) is None

def test_executor_dry_run_mode_simulates_without_calling_exchange(mocker):
    mocker.patch.object(settings, "auto_trade_enabled", True)
    mocker.patch.object(settings, "auto_trade_dry_run", True)
    mocker.patch.object(settings, "max_trade_usdt", 25.0)
    mocker.patch.object(settings, "account_balance", None)

    saved_positions = {}
    mocker.patch("jc_trading_ai.executor.load_positions", return_value=saved_positions)
    mock_save = mocker.patch("jc_trading_ai.executor.save_positions")
    mock_client = mocker.patch("jc_trading_ai.executor._get_coinsph_client")

    result = executor.execute_spot_signal(_sample_buy_signal(entry=200.0))

    assert result == {
        "mode": "DRY_RUN",
        "asset": "SOL/USDT",
        "qty": 0.125,
        "usdt": 25.0,
    }
    assert mock_client.call_count == 0
    assert mock_save.call_count == 1
    assert saved_positions["SOL/USDT"]["dry_run"] is True

def test_calculate_order_usdt_respects_max_trade_and_1r_caps(mocker):
    sig = _sample_buy_signal(entry=200.0, sl=197.0)  # Stop distance = $3.00

    # Case 1: 1R notional ($666.67) exceeds MAX_TRADE_USDT ($25.0) -> capped at $25.0
    mocker.patch.object(settings, "account_balance", 1000.0)
    mocker.patch.object(settings, "risk_per_trade_pct", 1.0)
    mocker.patch.object(settings, "max_trade_usdt", 25.0)
    assert executor.calculate_order_usdt(sig, free_usdt=500.0) == 25.0

    # Case 2: 1R notional ($13.33 on a $200 account) is smaller than MAX_TRADE_USDT ($25.0) -> uses $13.33
    mocker.patch.object(settings, "account_balance", 20.0)
    assert executor.calculate_order_usdt(sig, free_usdt=500.0) == 13.33

    # Case 3: Free USDT balance is low ($10.0) -> capped at 98% of free balance ($9.80)
    assert executor.calculate_order_usdt(sig, free_usdt=10.0) == 9.8

def test_executor_live_places_market_buy_resting_tp_and_saves_position(mocker):
    mocker.patch.object(settings, "auto_trade_enabled", True)
    mocker.patch.object(settings, "auto_trade_dry_run", False)
    mocker.patch.object(settings, "max_trade_usdt", 25.0)
    mocker.patch.object(settings, "account_balance", None)
    mocker.patch.object(settings, "max_open_positions", 3)

    saved_positions = {}
    mocker.patch("jc_trading_ai.executor.load_positions", return_value=saved_positions)
    mock_save = mocker.patch("jc_trading_ai.executor.save_positions")

    mock_exchange = MagicMock()
    mock_exchange.load_markets.return_value = {
        "SOL/USDT": {"symbol": "SOL/USDT", "limits": {"cost": {"min": 5.0}, "amount": {"min": 0.001}}}
    }
    mock_exchange.fetch_balance.side_effect = [
        {"USDT": {"free": 100.0}},
        {"SOL": {"free": 0.1248}},
    ]
    mock_exchange.amount_to_precision.side_effect = lambda sym, amt: f"{amt:.4f}"
    mock_exchange.price_to_precision.side_effect = lambda sym, px: f"{px:.2f}"
    mock_exchange.create_market_buy_order.return_value = {
        "average": 200.2,
        "filled": 0.125,
    }
    mocker.patch("jc_trading_ai.executor._get_coinsph_client", return_value=mock_exchange)

    result = executor.execute_spot_signal(_sample_buy_signal(entry=200.0, sl=197.0, tp=205.0))

    assert result == {
        "mode": "LIVE",
        "asset": "SOL/USDT",
        "qty": 0.1248,
        "entry_price": 200.2,
    }
    mock_exchange.create_market_buy_order.assert_called_once_with("SOL/USDT", 0.125)
    mock_exchange.create_limit_sell_order.assert_called_once_with("SOL/USDT", 0.1248, 205.0)
    assert mock_save.call_count == 1
    assert saved_positions["SOL/USDT"]["entry_price"] == 200.2
    assert saved_positions["SOL/USDT"]["auto_executed"] is True

def test_executor_respects_max_open_positions_limit(mocker):
    mocker.patch.object(settings, "auto_trade_enabled", True)
    mocker.patch.object(settings, "auto_trade_dry_run", True)
    mocker.patch.object(settings, "max_open_positions", 2)
    mocker.patch(
        "jc_trading_ai.executor.load_positions",
        return_value={"BTC/USDT": {}, "ETH/USDT": {}},
    )

    assert executor.execute_spot_signal(_sample_buy_signal(asset="SOL/USDT")) is None

def test_executor_live_stop_loss_exit_cancels_tp_and_market_sells(mocker):
    mocker.patch.object(settings, "auto_trade_enabled", True)
    mocker.patch.object(settings, "auto_trade_dry_run", False)

    positions = {
        "SOL/USDT": {
            "entry_price": 200.0,
            "qty": 0.125,
            "stop_loss": 197.0,
            "take_profit": 205.0,
            "tp_order_id": "tp-order-123",
            "opened_at": 1700000000.0,
            "auto_executed": True,
        }
    }
    mocker.patch("jc_trading_ai.executor.load_positions", return_value=positions)
    mock_save = mocker.patch("jc_trading_ai.executor.save_positions")
    mock_append_history = mocker.patch("jc_trading_ai.executor._append_closed_trade")

    mock_exchange = MagicMock()
    mock_exchange.fetch_balance.return_value = {"SOL": {"free": 0.125}}
    mock_exchange.amount_to_precision.side_effect = lambda sym, amt: f"{amt:.4f}"
    mock_exchange.create_market_sell_order.return_value = {
        "average": 196.8,
        "filled": 0.125,
    }
    mocker.patch("jc_trading_ai.executor._get_coinsph_client", return_value=mock_exchange)

    exit_sig = IntradaySignal(
        asset="SOL/USDT",
        action="SELL",
        confidence="HIGH",
        entry_price=196.8,
        stop_loss=197.0,
        take_profit=205.0,
        reasoning="HOLDING EXIT: Stop-loss `197.0` hit (PnL: -1.60% from `200.0`).",
    )

    result = executor.execute_spot_signal(exit_sig)

    assert result == {
        "mode": "LIVE_EXIT",
        "asset": "SOL/USDT",
        "exit_price": 196.8,
        "pnl_pct": -1.6,
    }
    mock_exchange.cancel_order.assert_called_once_with("tp-order-123", "SOL/USDT")
    mock_exchange.create_market_sell_order.assert_called_once_with("SOL/USDT", 0.125)
    assert mock_append_history.call_count == 1
    assert "SOL/USDT" not in positions
    assert mock_save.call_count == 1

def test_check_coinsph_connection_reports_balances_and_supported_pairs(mocker):
    mocker.patch.object(settings, "crypto_watchlist", "BTC/USDT,ETH/USDT,SLP/USDT")

    mock_exchange = MagicMock()
    mock_exchange.load_markets.return_value = {
        "BTC/USDT": {"symbol": "BTC/USDT"},
        "ETH/USDT": {"symbol": "ETH/USDT"},
    }
    mock_exchange.fetch_balance.return_value = {
        "free": {
            "USDT": 125.50,
            "SOL": 0.5,
            "BTC": 0.0,
        }
    }
    mocker.patch("jc_trading_ai.executor._get_coinsph_client", return_value=mock_exchange)

    result = executor.check_coinsph_connection()

    assert result["ok"] is True
    assert result["free_usdt"] == 125.50
    assert result["balances"] == {"USDT": 125.5, "SOL": 0.5}
    assert result["supported_pairs"] == ["BTC/USDT", "ETH/USDT"]
    assert result["unsupported_pairs"] == ["SLP/USDT"]

def test_sync_filled_tp_orders_closes_filled_position_and_logs_pnl(mocker):
    mocker.patch.object(settings, "auto_trade_enabled", True)
    mocker.patch.object(settings, "auto_trade_dry_run", False)

    positions = {
        "SOL/USDT": {
            "entry_price": 200.0,
            "qty": 0.125,
            "stop_loss": 197.0,
            "take_profit": 205.0,
            "tp_order_id": "tp-filled-999",
            "opened_at": 1700000000.0,
            "auto_executed": True,
        },
        "ETH/USDT": {
            "entry_price": 3000.0,
            "qty": 0.01,
            "stop_loss": 2950.0,
            "take_profit": 3100.0,
            "tp_order_id": "tp-open-888",
            "opened_at": 1700000000.0,
            "auto_executed": True,
        },
    }
    mocker.patch("jc_trading_ai.executor.load_positions", return_value=positions)
    mock_save = mocker.patch("jc_trading_ai.executor.save_positions")
    mock_append_history = mocker.patch("jc_trading_ai.executor._append_closed_trade")

    mock_exchange = MagicMock()
    mock_exchange.fetch_order.side_effect = [
        {"id": "tp-filled-999", "status": "closed", "average": 205.0, "filled": 0.125},
        {"id": "tp-open-888", "status": "open", "filled": 0.0},
    ]
    mocker.patch("jc_trading_ai.executor._get_coinsph_client", return_value=mock_exchange)

    events = executor.sync_filled_tp_orders()

    assert len(events) == 1
    assert events[0]["asset"] == "SOL/USDT"
    assert events[0]["pnl_pct"] == 2.5
    assert events[0]["pnl_usd"] == 0.62
    assert "SOL/USDT" not in positions
    assert "ETH/USDT" in positions
    assert mock_append_history.call_count == 1
    assert mock_save.call_count == 1

def test_executor_live_stop_loss_exit_caps_sell_at_tracked_qty(mocker):
    mocker.patch.object(settings, "auto_trade_enabled", True)
    mocker.patch.object(settings, "auto_trade_dry_run", False)

    positions = {
        "SOL/USDT": {
            "entry_price": 200.0,
            "qty": 0.125,
            "stop_loss": 197.0,
            "take_profit": 205.0,
            "tp_order_id": "tp-order-456",
            "opened_at": 1700000000.0,
            "auto_executed": True,
        }
    }
    mocker.patch("jc_trading_ai.executor.load_positions", return_value=positions)
    mocker.patch("jc_trading_ai.executor.save_positions")
    mocker.patch("jc_trading_ai.executor._append_closed_trade")

    mock_exchange = MagicMock()
    # Wallet holds 1.500 SOL total (1.375 pre-existing + 0.125 from bot trade)
    mock_exchange.fetch_balance.return_value = {"SOL": {"free": 1.5}}
    mock_exchange.amount_to_precision.side_effect = lambda sym, amt: f"{amt:.4f}"
    mock_exchange.create_market_sell_order.return_value = {
        "average": 196.8,
        "filled": 0.125,
    }
    mocker.patch("jc_trading_ai.executor._get_coinsph_client", return_value=mock_exchange)

    exit_sig = IntradaySignal(
        asset="SOL/USDT",
        action="SELL",
        confidence="HIGH",
        entry_price=196.8,
        stop_loss=197.0,
        take_profit=205.0,
        reasoning="HOLDING EXIT: Stop-loss `197.0` hit (PnL: -1.60% from `200.0`).",
    )

    executor.execute_spot_exit(exit_sig)

    mock_exchange.create_market_sell_order.assert_called_once_with("SOL/USDT", 0.125)

def test_executor_skips_trade_when_tp_too_small_after_fees(mocker):
    mocker.patch.object(settings, "auto_trade_enabled", True)
    mocker.patch.object(settings, "auto_trade_dry_run", True)
    mocker.patch.object(settings, "spot_fee_pct", 0.25)
    mocker.patch("jc_trading_ai.executor.load_positions", return_value={})

    # Entry 100.0 -> TP 100.50 (+0.50% gross - 0.50% fees = 0.00% net < 0.30% min)
    result = executor.execute_spot_signal(_sample_buy_signal(entry=100.0, sl=99.5, tp=100.5))
    assert result is None
