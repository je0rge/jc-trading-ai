from unittest.mock import MagicMock
from jc_trading_ai import portfolio
from jc_trading_ai.config import settings

def test_sync_telegram_commands_tracks_buy_and_sell(mocker, tmp_path):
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

    # Simulate current price rallying to 166.5 (above 165.0 take-profit)
    candles = [[1700000000000 + i * 900_000, 165.0, 167.0, 164.5, 166.5, 1500.0] for i in range(30)]
    mocker.patch("jc_trading_ai.portfolio._fetch_ohlcv_with_fallback", return_value=candles)

    signals = portfolio.evaluate_open_positions(positions)

    assert len(signals) == 1
    assert signals[0].asset == "SOL/USDT"
    assert signals[0].action == "SELL"
    assert "Take-profit" in signals[0].reasoning

def test_buy_with_quantity_and_partial_sell(mocker, tmp_path):
    mocker.patch.object(portfolio, "_LOCAL_PORTFOLIO_FILE", tmp_path / "portfolio.json")
    mocker.patch.object(portfolio, "_upstash_enabled", return_value=False)
    mocker.patch.object(portfolio, "_in_memory_offset", 0)
    mocker.patch.object(portfolio, "_compute_default_levels", return_value=(180.0, 220.0))

    mock_reply = mocker.patch("jc_trading_ai.portfolio._reply_telegram")
    mock_history = mocker.patch("jc_trading_ai.portfolio._append_closed_trade")
    mock_get = mocker.patch("jc_trading_ai.portfolio.requests.get")

    # 1. Buy 10 SOL at $200.00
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
    assert "$2,000.00" in mock_reply.call_args[0][0]

    # 2. Partial sell: sell 4 SOL at $210.00 (+5.0% / +$40.00), leaving 6 SOL open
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
    assert "+$40.00" in mock_reply.call_args[0][0]
    assert mock_history.call_args[0][0]["pnl_usd"] == 40.0

    # 3. Full sell of remaining 6 SOL at $220.00 (+10.0% / +$120.00)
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
    assert "+$120.00" in mock_reply.call_args[0][0]
    assert mock_history.call_args[0][0]["pnl_usd"] == 120.0
