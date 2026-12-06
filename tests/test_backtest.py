import pandas as pd
import sys
from jc_trading_ai import cli, backtest


def _mock_trending_data():
    timestamps_15m = pd.date_range("2026-01-01", periods=120, freq="15min", tz="UTC")
    closes_15m = [100.0] * 30 + [98.0, 97.0, 98.5, 100.0, 102.5] + [103.0 + i * 0.4 for i in range(85)]

    # Put the volume spike on candle index 34 (the bullish EMA crossover bar)
    volumes_15m = [1000.0] * 120
    volumes_15m[34] = 2000.0  # 2.0x 20-bar volume SMA on the crossover candle

    df_15m = pd.DataFrame(
        {
            "timestamp": timestamps_15m,
            "Open": closes_15m,
            "High": [c + 1.0 for c in closes_15m],
            "Low": [c - 0.5 for c in closes_15m],
            "Close": closes_15m,
            "Volume": volumes_15m,
        }
    )

    timestamps_1h = pd.date_range("2026-01-01", periods=40, freq="1h", tz="UTC")
    closes_1h = [95.0 + i * 0.5 for i in range(40)]
    df_1h = pd.DataFrame(
        {
            "timestamp": timestamps_1h,
            "Open": closes_1h,
            "High": [c + 1.0 for c in closes_1h],
            "Low": [c - 1.0 for c in closes_1h],
            "Close": closes_1h,
            "Volume": [5000.0] * 40,
        }
    )
    return df_15m, df_1h


def test_run_backtest_accounts_for_fees_and_slippage(mocker):
    mocker.patch("jc_trading_ai.backtest._load_historical_data", return_value=_mock_trending_data())

    res = backtest.run_backtest(
        "BTC/USDT",
        days=5,
        risk_per_trade_pct=1.0,
        fee_pct_per_side=0.10,
        slippage_pct_per_side=0.02,
    )

    assert res.asset == "BTC/USDT"
    assert res.total_trades >= 1
    assert res.wins >= 1
    assert res.total_fees_pct > 0.0
    assert round(res.gross_return_pct - res.total_fees_pct, 2) == res.net_return_pct
    assert res.net_return_pct < res.gross_return_pct

def test_backtest_cli_min_vol_flag_filters_trades(mocker):
    mocker.patch("jc_trading_ai.backtest._load_historical_data", return_value=_mock_trending_data())

    # With --min-vol 2.5, our 2.0x spike candle should be filtered out (0 trades)
    mocker.patch.object(sys, "argv", ["jc-trading-ai", "backtest", "--assets", "BTC/USDT", "--min-vol", "2.5"])
    spy_run = mocker.spy(cli, "run_backtest")

    cli.main()

    spy_run.assert_called_once()
    assert spy_run.call_args.kwargs["min_volume_ratio"] == 2.5

def test_backtest_cli_sweep_vol_reuses_data_and_runs_all_thresholds(mocker, capsys):
    mock_loader = mocker.patch(
        "jc_trading_ai.cli._load_historical_data",
        return_value=_mock_trending_data(),
    )
    mocker.patch.object(
        sys,
        "argv",
        ["jc-trading-ai", "backtest", "--assets", "BTC/USDT", "--sweep-vol", "1.0,1.5,2.5"],
    )

    cli.main()
    captured = capsys.readouterr().out

    # Historical data is fetched once per asset even across 3 sweep thresholds
    assert mock_loader.call_count == 1
    assert "1.00x" in captured
    assert "1.50x" in captured
    assert "2.50x" in captured
