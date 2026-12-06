import numpy as np
import pandas as pd
from jc_trading_ai.config import settings

def _calc_ema(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(span=length, adjust=False).mean()

def _calc_rsi(series: pd.Series, length: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / length, min_periods=length, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / length, min_periods=length, adjust=False).mean()

    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    rsi = np.where((avg_loss == 0) & (avg_gain > 0), 100.0, rsi)
    rsi = np.where((avg_loss == 0) & (avg_gain == 0), 50.0, rsi)
    return pd.Series(rsi, index=series.index)

def _calc_atr(df: pd.DataFrame, length: int = 14) -> pd.Series:
    prev_close = df["Close"].shift(1)
    tr = pd.concat(
        [
            df["High"] - df["Low"],
            (df["High"] - prev_close).abs(),
            (df["Low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / length, min_periods=length, adjust=False).mean()

def compute_indicators(df: pd.DataFrame, min_volume_ratio: float | None = None) -> dict:
    threshold = settings.min_volume_ratio if min_volume_ratio is None else min_volume_ratio

    df = df.copy()
    df["EMA_9"] = _calc_ema(df["Close"], length=9)
    df["EMA_21"] = _calc_ema(df["Close"], length=21)
    df["RSI_14"] = _calc_rsi(df["Close"], length=14)
    df["ATR_14"] = _calc_atr(df, length=14)
    df["VOL_SMA_20"] = df["Volume"].rolling(window=20, min_periods=1).mean()

    curr = df.iloc[-1]
    prev = df.iloc[-2]

    vol_sma = float(curr["VOL_SMA_20"])
    volume_ratio = (float(curr["Volume"]) / vol_sma) if vol_sma > 0 else 0.0
    volume_confirmed = volume_ratio >= threshold

    bull_cross = prev["EMA_9"] <= prev["EMA_21"] and curr["EMA_9"] > curr["EMA_21"]
    bear_cross = prev["EMA_9"] >= prev["EMA_21"] and curr["EMA_9"] < curr["EMA_21"]
    rsi_extreme = curr["RSI_14"] < 32 or curr["RSI_14"] > 68

    raw_signal = bull_cross or bear_cross or rsi_extreme
    triggered = bool(raw_signal and volume_confirmed)

    if not triggered:
        reason = "Low volume chop" if raw_signal else "None"
    elif bull_cross:
        reason = "Bullish EMA 9/21 cross"
    elif bear_cross:
        reason = "Bearish EMA 9/21 cross"
    else:
        reason = "RSI extreme zone"

    return {
        "close": round(float(curr["Close"]), 4),
        "ema_9": round(float(curr["EMA_9"]), 4),
        "ema_21": round(float(curr["EMA_21"]), 4),
        "rsi_14": round(float(curr["RSI_14"]), 2),
        "atr_14": round(float(curr["ATR_14"]), 4),
        "volume_ratio": round(volume_ratio, 2),
        "volume_confirmed": bool(volume_confirmed),
        "triggered": triggered,
        "trigger_reason": reason,
    }
