from unittest.mock import MagicMock
from jc_trading_ai import digest

def test_send_daily_digest_includes_holdings_pinned_and_movers(mocker):
    mocker.patch(
        "jc_trading_ai.digest.sync_telegram_commands",
        return_value={
            "SOL/USDT": {
                "entry_price": 150.0,
                "stop_loss": 140.0,
                "take_profit": 170.0,
                "opened_at": 1700000000.0,
            }
        },
    )
    sample_snapshots = [
        {
            "asset": "BTC/USDT",
            "pinned": True,
            "price": 95000.0,
            "change_24h_pct": 2.45,
            "h1_trend": "BULLISH",
            "h1_rsi": 61.2,
            "m15_vol_ratio": 1.35,
        },
        {
            "asset": "SOL/USDT",
            "pinned": True,
            "price": 165.0,
            "change_24h_pct": 6.10,
            "h1_trend": "BULLISH",
            "h1_rsi": 64.0,
            "m15_vol_ratio": 1.50,
        },
        {
            "asset": "XRP/USDT",
            "pinned": False,
            "price": 2.40,
            "change_24h_pct": 11.80,
            "h1_trend": "BULLISH",
            "h1_rsi": 72.1,
            "m15_vol_ratio": 2.10,
        },
    ]
    mocker.patch("jc_trading_ai.digest.collect_market_snapshots", return_value=sample_snapshots)

    mock_llm = MagicMock()
    mock_llm.invoke.return_value.content = "• SOL/USDT holding is up +10.0% toward take-profit.\n• XRP/USDT leads top movers."
    mocker.patch("jc_trading_ai.digest.ChatGoogleGenerativeAI", return_value=mock_llm)

    mock_post = mocker.patch("jc_trading_ai.digest.requests.post")

    msg = digest.send_daily_digest()

    assert "DAILY CRYPTO DIGEST" in msg
    assert "Open Holdings:" in msg
    assert "+10.0% vs <code>150.0</code>" in msg
    assert "Pinned Watchlist:" in msg
    assert "Top-Volume Movers (24h):" in msg
    assert "XRP/USDT" in msg
    assert mock_post.call_count == 1
