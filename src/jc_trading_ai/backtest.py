from dataclasses import dataclass
import pandas as pd
from jc_trading_ai.config import settings
from jc_trading_ai.fetchers import _fetch_ohlcv_with_fallback
from jc_trading_ai.indicators import _calc_atr, _calc_ema, _calc_rsi

@dataclass
class BacktestResult:
    asset: str
    candles: int
    total_trades: int
    wins: int
    losses: int
    win_rate: float
    profit_factor: float
    gross_return_pct: float
    total_fees_pct: float
    net_return_pct: float
    max_drawdown_pct: float

def _load_historical_data(asset: str, days: int = 30) -> tuple[pd.DataFrame, pd.DataFrame]:
    limit_15m = min(days * 96, 1000)
    limit_1h = min(days * 24 + 50, 1000)
    raw_15m = _fetch_ohlcv_with_fallback(asset, timeframe="15m", limit=limit_15m)
    raw_1h = _fetch_ohlcv_with_fallback(asset, timeframe="1h", limit=limit_1h)

    cols = ["ts", "Open", "High", "Low", "Close", "Volume"]
    df_15m = pd.DataFrame(raw_15m, columns=cols)
    df_1h = pd.DataFrame(raw_1h, columns=cols)
    df_15m["timestamp"] = pd.to_datetime(df_15m["ts"], unit="ms", utc=True)
    df_1h["timestamp"] = pd.to_datetime(df_1h["ts"], unit="ms", utc=True)

    return df_15m, df_1h

def run_backtest(
    asset: str,
    days: int = 30,
    risk_per_trade_pct: float = 1.0,
    sl_atr_mult: float = 1.5,
    tp_atr_mult: float = 2.5,
    fee_pct_per_side: float = 0.10,
    slippage_pct_per_side: float = 0.02,
    min_volume_ratio: float | None = None,
    preloaded_data: tuple[pd.DataFrame, pd.DataFrame] | None = None,
) -> BacktestResult:
    vol_threshold = settings.min_volume_ratio if min_volume_ratio is None else min_volume_ratio

    if preloaded_data is not None:
        df_15m, df_1h = preloaded_data[0].copy(), preloaded_data[1].copy()
    else:
        df_15m, df_1h = _load_historical_data(asset, days=days)

    if len(df_15m) < 40 or len(df_1h) < 30:
        raise ValueError(f"Insufficient historical candles returned for {asset}")

    df_15m = df_15m.sort_values("timestamp").reset_index(drop=True)
    df_1h = df_1h.sort_values("timestamp").reset_index(drop=True)

    # 15m indicators + 20-bar volume SMA
    df_15m["EMA_9"] = _calc_ema(df_15m["Close"], 9)
    df_15m["EMA_21"] = _calc_ema(df_15m["Close"], 21)
    df_15m["RSI_14"] = _calc_rsi(df_15m["Close"], 14)
    df_15m["ATR_14"] = _calc_atr(df_15m, 14)
    df_15m["VOL_SMA_20"] = df_15m["Volume"].rolling(window=20, min_periods=1).mean()

    # 1h trend filter (shifted by 1 bar so only completed 1h candles are used)
    df_1h["H1_EMA_21"] = _calc_ema(df_1h["Close"], 21)
    df_1h["H1_Trend_Bull"] = (df_1h["Close"] > df_1h["H1_EMA_21"]).shift(1)
    df_1h["H1_Trend_Bear"] = (df_1h["Close"] < df_1h["H1_EMA_21"]).shift(1)

    merged = pd.merge_asof(
        df_15m,
        df_1h[["timestamp", "H1_Trend_Bull", "H1_Trend_Bear"]],
        on="timestamp",
        direction="backward",
    )

    equity = 100.0
    peak_equity = 100.0
    max_drawdown = 0.0
    wins = 0
    losses = 0
    gross_profit = 0.0
    gross_loss = 0.0
    total_gross_pnl = 0.0
    total_fees_drag = 0.0

    in_trade = False
    direction = ""
    stop_loss = 0.0
    take_profit = 0.0
    round_trip_cost_in_r = 0.0

    round_trip_friction_pct = 2.0 * (fee_pct_per_side + slippage_pct_per_side)

    for i in range(25, len(merged)):
        row = merged.iloc[i]
        prev = merged.iloc[i - 1]

        if in_trade:
            hit_sl = (row["Low"] <= stop_loss) if direction == "BUY" else (row["High"] >= stop_loss)
            hit_tp = (row["High"] >= take_profit) if direction == "BUY" else (row["Low"] <= take_profit)

            if hit_sl or hit_tp:
                fee_drag_pct = risk_per_trade_pct * round_trip_cost_in_r
                if hit_sl:
                    gross_pnl = -risk_per_trade_pct
                else:
                    rr_ratio = tp_atr_mult / sl_atr_mult
                    gross_pnl = risk_per_trade_pct * rr_ratio

                net_pnl = gross_pnl - fee_drag_pct
                equity += net_pnl
                total_gross_pnl += gross_pnl
                total_fees_drag += fee_drag_pct

                if net_pnl > 0:
                    wins += 1
                    gross_profit += net_pnl
                else:
                    losses += 1
                    gross_loss += abs(net_pnl)

                in_trade = False
                peak_equity = max(peak_equity, equity)
                drawdown = ((peak_equity - equity) / peak_equity) * 100.0
                max_drawdown = max(max_drawdown, drawdown)
            continue

        atr = float(row["ATR_14"])
        entry = float(row["Close"])
        vol_sma = float(row["VOL_SMA_20"])
        if pd.isna(atr) or atr <= 0 or entry <= 0 or vol_sma <= 0:
            continue

        volume_confirmed = (float(row["Volume"]) / vol_sma) >= vol_threshold
        if not volume_confirmed:
            continue

        bull_cross = prev["EMA_9"] <= prev["EMA_21"] and row["EMA_9"] > row["EMA_21"]
        bear_cross = prev["EMA_9"] >= prev["EMA_21"] and row["EMA_9"] < row["EMA_21"]

        stop_distance = sl_atr_mult * atr
        stop_distance_pct = (stop_distance / entry) * 100.0
        round_trip_cost_in_r = round_trip_friction_pct / stop_distance_pct

        if bull_cross and bool(row["H1_Trend_Bull"]):
            in_trade = True
            direction = "BUY"
            stop_loss = entry - stop_distance
            take_profit = entry + (tp_atr_mult * atr)
        elif bear_cross and bool(row["H1_Trend_Bear"]):
            in_trade = True
            direction = "SELL"
            stop_loss = entry + stop_distance
            take_profit = entry - (tp_atr_mult * atr)

    total_trades = wins + losses
    win_rate = (wins / total_trades * 100.0) if total_trades > 0 else 0.0
    profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else (float("inf") if gross_profit > 0 else 0.0)

    return BacktestResult(
        asset=asset,
        candles=len(merged),
        total_trades=total_trades,
        wins=wins,
        losses=losses,
        win_rate=round(win_rate, 2),
        profit_factor=round(profit_factor, 2),
        gross_return_pct=round(total_gross_pnl, 2),
        total_fees_pct=round(total_fees_drag, 2),
        net_return_pct=round(equity - 100.0, 2),
        max_drawdown_pct=round(max_drawdown, 2),
    )
