from unittest.mock import MagicMock
from jc_trading_ai import fetchers

def test_crypto_fetcher_falls_back_to_bybit_when_kraken_fails(mocker):
    sample_candles = [
        [1700000000000 + i * 900_000, 100.0, 101.0, 99.0, 100.0, 500.0]
        for i in range(40)
    ]

    mock_kraken = MagicMock()
    mock_kraken.fetch_ohlcv.side_effect = RuntimeError("Kraken temporary error")

    mock_coinbase = MagicMock()
    mock_coinbase.fetch_ohlcv.side_effect = RuntimeError("Coinbase temporary error")

    mock_bybit = MagicMock()
    mock_bybit.fetch_ohlcv.return_value = sample_candles

    mocker.patch("jc_trading_ai.fetchers.ccxt.kraken", return_value=mock_kraken)
    mocker.patch("jc_trading_ai.fetchers.ccxt.coinbase", return_value=mock_coinbase)
    mocker.patch("jc_trading_ai.fetchers.ccxt.bybit", return_value=mock_bybit)

    result = fetchers.fetch_crypto_setup("SOL/USDT")

    assert result is None
    assert mock_kraken.fetch_ohlcv.call_count == 4
    assert mock_bybit.fetch_ohlcv.call_count == 2

def test_get_crypto_scan_universe_combines_watchlist_and_top_volume(mocker):
    mock_exchange = MagicMock()
    mock_exchange.fetch_tickers.return_value = {
        "BTC/USDT": {"quoteVolume": 500_000_000},
        "USDC/USDT": {"quoteVolume": 400_000_000},  # Should be excluded (stablecoin)
        "XRP/USDT": {"quoteVolume": 300_000_000},
        "DOGE/USDT": {"quoteVolume": 200_000_000},
        "AVAX/USDT": {"quoteVolume": 100_000_000},
        "ADA/EUR": {"quoteVolume": 900_000_000},    # Should be excluded (non-USDT)
    }
    mocker.patch("jc_trading_ai.fetchers.ccxt.kraken", return_value=mock_exchange)
    mocker.patch.object(fetchers.settings, "crypto_watchlist", "BTC/USDT,ETH/USDT,SOL/USDT")
    mocker.patch.object(fetchers.settings, "top_crypto_volume_limit", 2)

    universe = fetchers.get_crypto_scan_universe()

    # Pinned watchlist first (BTC, ETH, SOL), followed by top 2 non-pinned/non-stablecoin pairs (XRP, DOGE)
    assert universe == ["BTC/USDT", "ETH/USDT", "SOL/USDT", "XRP/USDT"]
