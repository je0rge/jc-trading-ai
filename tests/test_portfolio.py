import time
from unittest.mock import MagicMock
from jc_trading_ai import portfolio
from jc_trading_ai.config import settings

def test_sync_telegram_commands_tracks_buy_and_sell(mocker, tmp_path):
    mocker.patch.object(settings, "spot_fee_pct", 0.0)
    mocker.patch.object(portfolio, "_LOCAL_PORTFOLIO_FILE", tmp_path / "portfolio.json")
    mocker.patch.object(portfolio, "_upstash_enabled", return_value=False)
    mocker.patch.object(portfolio, "_in_memory_offset", 0)
    mocker.patch.object(portfolio, "_compute_default_levels", return_value=(92000.0, 99000.0))

    mock_reply = mocker.patch("jc_trading_ai.portfolio._reply_telegram")
    mock_get = mocker.patch("jc_trading_ai.portfolio.requests.get")

    # Simulate /buy BTC/USDT 95000 from authorized chat_id + an ignored message from another user
    mock_get.return_value.json.return_value = {
        "result": [
            {
                "update_id": 101,
                "message": {
                    "chat": {"id": "999999999"},
                    "text": "/buy ETH/USDT 3000",
                },
            },
            {
                "update_id": 102,
                "message": {
                    "chat": {"id": settings.telegram_chat_id},
                    "text": "/buy BTC/USDT 95000",
                },
            },
        ]
    }

    positions = portfolio.sync_telegram_commands()

    assert "BTC/USDT" in positions
    assert "ETH/USDT" not in positions
    assert positions["BTC/USDT"]["entry_price"] == 95000.0
    assert positions["BTC/USDT"]["stop_loss"] == 92000.0
    assert mock_reply.call_count == 1

    # Now simulate /sell BTC/USDT
    mock_get.return_value.json.return_value = {
        "result": [
            {
                "update_id": 103,
                "message": {
                    "chat": {"id": settings.telegram_chat_id},
                    "text": "/sell BTC/USDT",
                },
            }
        ]
    }
    positions = portfolio.sync_telegram_commands()
    assert positions == {}

def test_evaluate_open_positions_triggers_take_profit_sell_signal(mocker):
    positions = {
        "SOL/USDT": {
            "entry_price": 150.0,
            "stop_loss": 142.0,
            "take_profit": 165.0,
            "opened_at": 1700000000.0,
        }
    }
    mocker.patch("jc_trading_ai.portfolio._reply_telegram")

    # Simulate current price rallying to 166.5 (above 165.0 take-profit)
    candles = [[1700000000000 + i * 900_000, 165.0, 167.0, 164.5, 166.5, 1500.0] for i in range(30)]
    mocker.patch("jc_trading_ai.portfolio._fetch_ohlcv_with_fallback", return_value=candles)

    signals = portfolio.evaluate_open_positions(positions)

    assert len(signals) == 1
    assert signals[0].asset == "SOL/USDT"
    assert signals[0].action == "SELL"
    assert "Take-profit" in signals[0].reasoning

def test_buy_with_quantity_and_partial_sell(mocker, tmp_path):
    mocker.patch.object(settings, "spot_fee_pct", 0.0)
    mocker.patch.object(portfolio, "_LOCAL_PORTFOLIO_FILE", tmp_path / "portfolio.json")
    mocker.patch.object(portfolio, "_upstash_enabled", return_value=False)
    mocker.patch.object(portfolio, "_in_memory_offset", 0)
    mocker.patch.object(portfolio, "_compute_default_levels", return_value=(180.0, 220.0))

    mock_reply = mocker.patch("jc_trading_ai.portfolio._reply_telegram")
    mock_history = mocker.patch("jc_trading_ai.portfolio._append_closed_trade")
    mock_get = mocker.patch("jc_trading_ai.portfolio.requests.get")

    # 1. Buy 10 SOL at $200.00 ($2,000.00 / ₱116,000.00)
    mock_get.return_value.json.return_value = {
        "result": [
            {
                "update_id": 201,
                "message": {
                    "chat": {"id": settings.telegram_chat_id},
                    "text": "/buy SOL/USDT 200 10",
                },
            }
        ]
    }
    positions = portfolio.sync_telegram_commands()
    assert positions["SOL/USDT"]["qty"] == 10.0
    assert "$2,000.00 / ₱116,000.00" in mock_reply.call_args[0][0]

    # 2. Partial sell: sell 4 SOL at $210.00 (+5.0% / +$40.00 / +₱2,320.00)
    mock_get.return_value.json.return_value = {
        "result": [
            {
                "update_id": 202,
                "message": {
                    "chat": {"id": settings.telegram_chat_id},
                    "text": "/sell SOL/USDT 210 4",
                },
            }
        ]
    }
    positions = portfolio.sync_telegram_commands()
    assert positions["SOL/USDT"]["qty"] == 6.0
    assert "Partial SELL" in mock_reply.call_args[0][0]
    assert "+$40.00 / +₱2,320.00" in mock_reply.call_args[0][0]
    assert mock_history.call_args[0][0]["pnl_usd"] == 40.0

    # 3. Full sell of remaining 6 SOL at $220.00 (+10.0% / +$120.00 / +₱6,960.00)
    mock_get.return_value.json.return_value = {
        "result": [
            {
                "update_id": 203,
                "message": {
                    "chat": {"id": settings.telegram_chat_id},
                    "text": "/sell SOL/USDT 220",
                },
            }
        ]
    }
    positions = portfolio.sync_telegram_commands()
    assert positions == {}
    assert "+$120.00 / +₱6,960.00" in mock_reply.call_args[0][0]
    assert mock_history.call_args[0][0]["pnl_usd"] == 120.0

def test_positions_summary_shows_total_portfolio_value_and_pnl_in_usd_and_php(mocker, tmp_path):
    mocker.patch.object(settings, "spot_fee_pct", 0.0)
    mocker.patch.object(portfolio, "_LOCAL_PORTFOLIO_FILE", tmp_path / "portfolio.json")
    mocker.patch.object(portfolio, "_upstash_enabled", return_value=False)
    mocker.patch.object(portfolio, "_in_memory_offset", 0)

    portfolio.save_positions(
        {
            "SOL/USDT": {
                "entry_price": 180.0,
                "qty": 5.0,
                "stop_loss": 170.0,
                "take_profit": 200.0,
            }
        }
    )

    # Mock live price of SOL/USDT = 200.0 -> Value = $1,000.00 / ₱58,000.00 | PnL = +$100.00 / +₱5,800.00
    mocker.patch(
        "jc_trading_ai.portfolio._fetch_ohlcv_with_fallback",
        return_value=[[1700000000000, 195.0, 202.0, 194.0, 200.0, 1000.0]],
    )
    mock_reply = mocker.patch("jc_trading_ai.portfolio._reply_telegram")
    mock_get = mocker.patch("jc_trading_ai.portfolio.requests.get")
    mock_get.return_value.json.return_value = {
        "result": [
            {
                "update_id": 301,
                "message": {
                    "chat": {"id": settings.telegram_chat_id},
                    "text": "/positions",
                },
            }
        ]
    }

    portfolio.sync_telegram_commands()
    reply_text = mock_reply.call_args[0][0]

    assert "Total Portfolio Value:</b> <code>$1,000.00 / ₱58,000.00</code>" in reply_text
    assert "Total Unrealized PnL:</b> <code>+$100.00 / +₱5,800.00</code>" in reply_text

def test_help_command_replies_with_command_cheatsheet(mocker, tmp_path):
    mocker.patch.object(portfolio, "_LOCAL_PORTFOLIO_FILE", tmp_path / "portfolio.json")
    mocker.patch.object(portfolio, "_upstash_enabled", return_value=False)
    mocker.patch.object(portfolio, "_in_memory_offset", 0)

    mock_reply = mocker.patch("jc_trading_ai.portfolio._reply_telegram")
    mock_get = mocker.patch("jc_trading_ai.portfolio.requests.get")
    mock_get.return_value.json.return_value = {
        "result": [
            {
                "update_id": 401,
                "message": {
                    "chat": {"id": settings.telegram_chat_id},
                    "text": "/help",
                },
            }
        ]
    }

    portfolio.sync_telegram_commands()
    reply_text = mock_reply.call_args[0][0]

    assert "JC-TRADING-AI COMMANDS" in reply_text
    assert "/buy SOL/USDT 185.50 5.5" in reply_text
    assert "/sell SOL/USDT 190.00 2.5" in reply_text
    assert "/positions" in reply_text

def test_status_command_reports_heartbeat_watchlist_and_autotrade_mode(mocker, tmp_path):
    mocker.patch.object(portfolio, "_LOCAL_PORTFOLIO_FILE", tmp_path / "portfolio.json")
    mocker.patch.object(portfolio, "_upstash_enabled", return_value=False)
    mocker.patch.object(portfolio, "_in_memory_offset", 0)
    mocker.patch.object(settings, "crypto_watchlist", "BTC/USDT,SOL/USDT,SLP/USDT")
    mocker.patch.object(settings, "auto_trade_enabled", True)
    mocker.patch.object(settings, "auto_trade_dry_run", True)
    mocker.patch("jc_trading_ai.portfolio.get_last_heartbeat", return_value=time.time() - 300)

    mock_reply = mocker.patch("jc_trading_ai.portfolio._reply_telegram")
    mock_get = mocker.patch("jc_trading_ai.portfolio.requests.get")
    mock_get.return_value.json.return_value = {
        "result": [
            {
                "update_id": 501,
                "message": {
                    "chat": {"id": settings.telegram_chat_id},
                    "text": "/status",
                },
            }
        ]
    }

    portfolio.sync_telegram_commands()
    reply_text = mock_reply.call_args[0][0]

    assert "JC-TRADING-AI STATUS" in reply_text
    assert "Active (<code>5m</code> ago)" in reply_text
    assert "Enabled (DRY-RUN" in reply_text
    assert "BTC/USDT, SOL/USDT, SLP/USDT" in reply_text

def test_positions_summary_displays_dry_run_badge_for_paper_trades(mocker, tmp_path):
    mocker.patch.object(portfolio, "_LOCAL_PORTFOLIO_FILE", tmp_path / "portfolio.json")
    mocker.patch.object(portfolio, "_upstash_enabled", return_value=False)
    mocker.patch.object(portfolio, "_in_memory_offset", 0)

    portfolio.save_positions(
        {
            "ETH/USDT": {
                "entry_price": 3000.0,
                "qty": 0.002667,
                "stop_loss": 2950.0,
                "take_profit": 3080.0,
                "dry_run": True,
            }
        }
    )

    mocker.patch(
        "jc_trading_ai.portfolio._fetch_ohlcv_with_fallback",
        return_value=[[1700000000000, 3010.0, 3020.0, 3005.0, 3015.0, 500.0]],
    )
    mock_reply = mocker.patch("jc_trading_ai.portfolio._reply_telegram")
    mock_get = mocker.patch("jc_trading_ai.portfolio.requests.get")
    mock_get.return_value.json.return_value = {
        "result": [
            {
                "update_id": 601,
                "message": {
                    "chat": {"id": settings.telegram_chat_id},
                    "text": "/positions",
                },
            }
        ]
    }

    portfolio.sync_telegram_commands()
    reply_text = mock_reply.call_args[0][0]

    assert "<b>ETH/USDT</b> (<code>0.002667</code>) <code>[DRY-RUN]</code>" in reply_text

def test_sync_telegram_commands_notifies_on_filled_coinsph_tp_order(mocker, tmp_path):
    mocker.patch.object(portfolio, "_LOCAL_PORTFOLIO_FILE", tmp_path / "portfolio.json")
    mocker.patch.object(portfolio, "_upstash_enabled", return_value=False)
    mocker.patch.object(portfolio, "_in_memory_offset", 0)

    mocker.patch(
        "jc_trading_ai.executor.sync_filled_tp_orders",
        return_value=[
            {
                "asset": "SOL/USDT",
                "entry_price": 200.0,
                "exit_price": 205.0,
                "qty": 0.125,
                "pnl_pct": 2.5,
                "pnl_usd": 0.62,
            }
        ],
    )
    mock_reply = mocker.patch("jc_trading_ai.portfolio._reply_telegram")
    mock_get = mocker.patch("jc_trading_ai.portfolio.requests.get")
    mock_get.return_value.json.return_value = {"result": []}

    portfolio.sync_telegram_commands()

    assert mock_reply.call_count == 1
    reply_text = mock_reply.call_args[0][0]
    assert "Coins.ph Take-Profit Filled: SOL/USDT" in reply_text
    assert "+2.5%" in reply_text
    assert "+$0.62 / +₱35.96" in reply_text

def test_positions_summary_deducts_round_trip_spot_fees(mocker, tmp_path):
    mocker.patch.object(portfolio, "_LOCAL_PORTFOLIO_FILE", tmp_path / "portfolio.json")
    mocker.patch.object(portfolio, "_upstash_enabled", return_value=False)
    mocker.patch.object(portfolio, "_in_memory_offset", 0)
    mocker.patch.object(settings, "spot_fee_pct", 0.25)  # 0.50% round-trip

    portfolio.save_positions(
        {
            "SOL/USDT": {
                "entry_price": 100.0,
                "qty": 1.0,
                "stop_loss": 97.0,
                "take_profit": 105.0,
            }
        }
    )

    mocker.patch(
        "jc_trading_ai.portfolio._fetch_ohlcv_with_fallback",
        return_value=[[1700000000000, 101.0, 102.5, 100.5, 102.0, 500.0]],
    )
    mock_reply = mocker.patch("jc_trading_ai.portfolio._reply_telegram")
    mock_get = mocker.patch("jc_trading_ai.portfolio.requests.get")
    mock_get.return_value.json.return_value = {
        "result": [
            {
                "update_id": 701,
                "message": {
                    "chat": {"id": settings.telegram_chat_id},
                    "text": "/positions",
                },
            }
        ]
    }

    portfolio.sync_telegram_commands()
    reply_text = mock_reply.call_args[0][0]

    # +2.00% gross - 0.50% round-trip fee = +1.50%; $2.00 gross - $0.505 fee = +$1.50
    assert "+1.50%" in reply_text
    assert "+$1.50 / +₱87.00" in reply_text
    assert "Gross: <code>+2.00%</code>" in reply_text

def test_sell_command_deducts_round_trip_spot_fees_from_reply(mocker, tmp_path):
    mocker.patch.object(portfolio, "_LOCAL_PORTFOLIO_FILE", tmp_path / "portfolio.json")
    mocker.patch.object(portfolio, "_upstash_enabled", return_value=False)
    mocker.patch.object(portfolio, "_in_memory_offset", 0)
    mocker.patch.object(settings, "spot_fee_pct", 0.25)  # 0.50% round-trip

    portfolio.save_positions(
        {
            "SOL/USDT": {
                "entry_price": 100.0,
                "qty": 1.0,
                "stop_loss": 97.0,
                "take_profit": 105.0,
            }
        }
    )

    mock_reply = mocker.patch("jc_trading_ai.portfolio._reply_telegram")
    mock_get = mocker.patch("jc_trading_ai.portfolio.requests.get")
    mock_get.return_value.json.return_value = {
        "result": [
            {
                "update_id": 801,
                "message": {
                    "chat": {"id": settings.telegram_chat_id},
                    "text": "/sell SOL/USDT 102.0",
                },
            }
        ]
    }

    portfolio.sync_telegram_commands()
    reply_text = mock_reply.call_args[0][0]

    # +2.00% gross - 0.50% round-trip fee = +1.50%; $2.00 gross - $0.505 fee = +$1.50
    assert "+1.5%" in reply_text
    assert "+$1.50 / +₱87.00" in reply_text