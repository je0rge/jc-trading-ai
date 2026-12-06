import numpy as np
import pandas as pd
from jc_trading_ai.indicators import compute_indicators

def _make_ohlcv(closes: list[float], final_volume: float = 1500.0) -> pd.DataFrame:
    close_arr = np.array(closes, dtype=float)
    volumes = np.full(len(close_arr), 1000.0)
    volumes[-1] = final_volume
    return pd.DataFrame(
        {
            "Open": close_arr,
            "High": close_arr + 1.0,
            "Low": close_arr - 1.0,
            "Close": close_arr,
            "Volume": volumes,
        }
    )

def test_bullish_ema_crossover_triggers_with_volume_confirmation():
    closes = [100.0] * 25 + [98.0, 97.0, 98.5, 100.0, 102.5]
    df = _make_ohlcv(closes, final_volume=1500.0)

    result = compute_indicators(df)

    assert result["triggered"] is True
    assert result["volume_confirmed"] is True
    assert result["volume_ratio"] > 1.2
    assert result["trigger_reason"] == "Bullish EMA 9/21 cross"

def test_crossover_blocked_when_volume_is_below_threshold():
    closes = [100.0] * 25 + [98.0, 97.0, 98.5, 100.0, 102.5]
    df = _make_ohlcv(closes, final_volume=900.0)  # 0.9x < 1.2x threshold

    result = compute_indicators(df)

    assert result["triggered"] is False
    assert result["volume_confirmed"] is False
    assert result["trigger_reason"] == "Low volume chop"

def test_bearish_ema_crossover_triggers_with_volume_confirmation():
    closes = [100.0] * 25 + [102.0, 103.0, 101.5, 100.0, 97.5]
    df = _make_ohlcv(closes, final_volume=1500.0)

    result = compute_indicators(df)

    assert result["triggered"] is True
    assert result["trigger_reason"] == "Bearish EMA 9/21 cross"

def test_rsi_oversold_extreme_triggers():
    closes = [150.0 - i * 1.5 for i in range(30)]
    df = _make_ohlcv(closes, final_volume=1500.0)

    result = compute_indicators(df)

    assert result["triggered"] is True
    assert result["trigger_reason"] == "RSI extreme zone"
    assert result["rsi_14"] < 32

def test_rsi_overbought_extreme_triggers():
    closes = [100.0 + i * 1.5 for i in range(30)]
    df = _make_ohlcv(closes, final_volume=1500.0)

    result = compute_indicators(df)

    assert result["triggered"] is True
    assert result["trigger_reason"] == "RSI extreme zone"
    assert result["rsi_14"] > 68

def test_flat_market_does_not_trigger():
    closes = [100.0] * 35
    df = _make_ohlcv(closes, final_volume=1500.0)

    result = compute_indicators(df)

    assert result["triggered"] is False
    assert result["trigger_reason"] == "None"
