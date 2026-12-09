import time
from jc_trading_ai import weekly
from jc_trading_ai.config import settings

def test_send_weekly_report_summarizes_closed_trades_and_health(mocker):
    now = time.time()
    mocker.patch("jc_trading_ai.weekly.sync_telegram_commands", return_value={})
    mocker.patch("jc_trading_ai.weekly.load_positions", return_value={"BTC/USDT": {"entry_price": 95000}})
    mocker.patch("jc_trading_ai.weekly.get_last_heartbeat", return_value=now - 300)  # 5 mins ago
    mocker.patch("jc_trading_ai.weekly._fetch_ohlcv_with_fallback", return_value=[[0, 1, 1, 1, 1, 1]])

    mocker.patch(
        "jc_trading_ai.weekly.load_closed_trades",
        return_value=[
            {
                "asset": "SOL/USDT",
                "entry_price": 150.0,
                "exit_price": 156.0,
                "pnl_pct": 4.0,
                "pnl_usd": 40.0,
                "closed_at": now - 86400,
            },
            {
                "asset": "ETH/USDT",
                "entry_price": 3200.0,
                "exit_price": 3136.0,
                "pnl_pct": -2.0,
                "pnl_usd": -12.5,
                "closed_at": now - 172800,
            },
        ],
    )
    mock_post = mocker.patch("jc_trading_ai.weekly.requests.post")

    msg = weekly.send_weekly_report(days=7)

    assert "WEEKLY STRATEGY &amp; HEALTH REPORT" in msg
    assert "Active (last scan 5m ago)" in msg
    assert "Kraken/Bybit feed healthy" in msg
    assert "<code>2</code> (<code>1W</code> / <code>1L</code>)" in msg
    assert "Win Rate:</b> <code>50.0%</code>" in msg
    assert "Net Realized PnL (2 sized):</b> <code>+$27.50 / +₱1,595.00</code>" in msg
    assert "SOL/USDT</code> (<code>+3.5%</code> / <code>+$40.00 / +₱2,320.00</code>)" in msg
    assert mock_post.call_count == 1

def test_weekly_report_deducts_round_trip_spot_fees(mocker):
    now = time.time()
    mocker.patch.object(settings, "spot_fee_pct", 0.25)  # 0.50% round-trip
    mocker.patch("jc_trading_ai.weekly.get_last_heartbeat", return_value=now - 60)
    mocker.patch("jc_trading_ai.weekly._fetch_ohlcv_with_fallback", return_value=[[0, 1, 1, 1, 1, 1]])
    mocker.patch("jc_trading_ai.weekly.load_positions", return_value={})
    mocker.patch(
        "jc_trading_ai.weekly.load_closed_trades",
        return_value=[
            {
                "asset": "SOL/USDT",
                "entry_price": 100.0,
                "exit_price": 102.0,
                "qty": 1.0,
                "pnl_pct": 2.0,
                "pnl_usd": 2.0,
                "closed_at": now - 3600,
            }
        ],
    )

    msg = weekly.generate_weekly_report(days=7)

    # +2.0% gross - 0.50% round-trip fee = +1.5% net; $2.00 gross - $0.505 fee = +$1.50
    assert "+1.5%" in msg
    assert "+$1.50 / +₱87.00" in msg
