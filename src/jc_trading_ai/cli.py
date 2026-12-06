import argparse
import sys
import time
from apscheduler.schedulers.blocking import BlockingScheduler
from jc_trading_ai.backtest import _load_historical_data, run_backtest
from jc_trading_ai.config import settings
from jc_trading_ai.digest import send_daily_digest
from jc_trading_ai.graph import build_graph
from jc_trading_ai.notifier import send_telegram_alert
from jc_trading_ai.schemas import IntradaySignal
from jc_trading_ai.weekly import send_weekly_report
from jc_trading_ai.executor import check_coinsph_connection

def _run_live(once: bool) -> None:
    app = build_graph()

    def run_cycle() -> None:
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Scanning intraday watchlists...")
        app.invoke({"candidates": [], "signals": []})

    run_cycle()

    if not once:
        scheduler = BlockingScheduler()
        scheduler.add_job(run_cycle, "cron", minute="1,16,31,46")
        print("jc-trading-ai scheduler started (runs at :01, :16, :31, :46). Press Ctrl+C to stop.")
        scheduler.start()

def _run_backtest(
    assets: list[str],
    days: int,
    risk: float,
    fee: float,
    slippage: float,
    min_vol: float,
) -> None:
    print(
        f"\nRunning {days}-day 15m backtest "
        f"(Risk: {risk}% | Min Vol: {min_vol}x | Fee/side: {fee}% | Slippage/side: {slippage}% | SL: 1.5x ATR | TP: 2.5x ATR)\n"
    )
    header = (
        f"{'ASSET':<12} {'TRADES':>7} {'WIN %':>8} {'PF':>7} "
        f"{'GROSS %':>9} {'FEES %':>8} {'NET %':>9} {'MAX DD %':>10}"
    )
    print(header)
    print("-" * len(header))

    for asset in assets:
        try:
            res = run_backtest(
                asset=asset,
                days=days,
                risk_per_trade_pct=risk,
                fee_pct_per_side=fee,
                slippage_pct_per_side=slippage,
                min_volume_ratio=min_vol,
            )
            print(
                f"{res.asset:<12} {res.total_trades:>7} {res.win_rate:>7.1f}% {res.profit_factor:>7.2f} "
                f"{res.gross_return_pct:>8.2f}% -{res.total_fees_pct:>6.2f}% "
                f"{res.net_return_pct:>8.2f}% {res.max_drawdown_pct:>9.2f}%"
            )
        except Exception as exc:
            print(f"{asset:<12} ERROR: {exc}")
    print()

def _run_backtest_sweep(
    assets: list[str],
    days: int,
    risk: float,
    fee: float,
    slippage: float,
    vol_thresholds: list[float],
) -> None:
    print(
        f"\nRunning {days}-day 15m Volume Threshold Sweep "
        f"(Thresholds: {', '.join(f'{v}x' for v in vol_thresholds)} | Risk: {risk}% | Fee/side: {fee}% | Slippage/side: {slippage}%)\n"
    )
    header = (
        f"{'ASSET':<12} {'MIN VOL':>8} {'TRADES':>7} {'WIN %':>8} {'PF':>7} "
        f"{'GROSS %':>9} {'FEES %':>8} {'NET %':>9} {'MAX DD %':>10}"
    )
    print(header)
    print("-" * len(header))

    for asset in assets:
        try:
            cached_data = _load_historical_data(asset=asset, days=days)
        except Exception as exc:
            print(f"{asset:<12} ERROR loading data: {exc}")
            continue

        for min_vol in vol_thresholds:
            try:
                res = run_backtest(
                    asset=asset,
                    days=days,
                    risk_per_trade_pct=risk,
                    fee_pct_per_side=fee,
                    slippage_pct_per_side=slippage,
                    min_volume_ratio=min_vol,
                    preloaded_data=cached_data,
                )
                print(
                    f"{res.asset:<12} {min_vol:>7.2f}x {res.total_trades:>7} {res.win_rate:>7.1f}% "
                    f"{res.profit_factor:>7.2f} {res.gross_return_pct:>8.2f}% -{res.total_fees_pct:>6.2f}% "
                    f"{res.net_return_pct:>8.2f}% {res.max_drawdown_pct:>9.2f}%"
                )
            except Exception as exc:
                print(f"{asset:<12} {min_vol:>7.2f}x ERROR: {exc}")
        print("-" * len(header))
    print()

def _run_test_alert(asset: str, action: str) -> None:
    sample_price = 65000.0
    atr = sample_price * 0.005
    stop_loss = round(sample_price - 1.5 * atr, 4) if action == "BUY" else round(sample_price + 1.5 * atr, 4)
    take_profit = round(sample_price + 2.5 * atr, 4) if action == "BUY" else round(sample_price - 2.5 * atr, 4)

    sample = IntradaySignal(
        asset=asset,
        action=action,
        confidence="HIGH",
        entry_price=sample_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        reasoning="TEST ALERT: 15m EMA 9/21 crossover confirmed with 1.4x volume above 1h EMA 21.",
    )
    send_telegram_alert(sample, bypass_cooldown=True)
    print(f"Test {action} alert for {asset} delivered to Telegram!")

def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "check-coinsph":
        check_coinsph_connection()
        return

    if len(sys.argv) > 1 and sys.argv[1] == "weekly-report":
        send_weekly_report()
        return

    if len(sys.argv) > 1 and sys.argv[1] == "test-alert":
        parser = argparse.ArgumentParser(prog="jc-trading-ai test-alert", description="Send a sample alert to Telegram")
        parser.add_argument("command", help="test-alert")
        parser.add_argument("--asset", type=str, default="BTC/USDT", help="Symbol to preview (default: BTC/USDT)")
        parser.add_argument("--action", type=str, choices=["BUY", "SELL"], default="BUY", help="BUY or SELL")
        args = parser.parse_args()
        _run_test_alert(asset=args.asset, action=args.action)
        return

    if len(sys.argv) > 1 and sys.argv[1] == "digest":
        send_daily_digest()
        return

    if len(sys.argv) > 1 and sys.argv[1] == "backtest":
        parser = argparse.ArgumentParser(prog="jc-trading-ai backtest", description="Backtest strategy on 15m data")
        parser.add_argument("command", help="backtest")
        parser.add_argument(
            "--assets",
            type=str,
            default=settings.crypto_symbols,
            help="Comma-separated symbols (default: your configured crypto)",
        )
        parser.add_argument("--days", type=int, default=14, help="Lookback window in days (default: 14)")
        parser.add_argument("--risk", type=float, default=1.0, help="Account risk %% per trade (default: 1.0)")
        parser.add_argument("--fee", type=float, default=0.10, help="Exchange fee %% per side (default: 0.10)")
        parser.add_argument("--slippage", type=float, default=0.02, help="Slippage %% per side (default: 0.02)")
        parser.add_argument(
            "--min-vol",
            type=float,
            default=settings.min_volume_ratio,
            help=f"Minimum volume ratio vs 20-bar SMA (default: {settings.min_volume_ratio})",
        )
        parser.add_argument(
            "--sweep-vol",
            type=str,
            default=None,
            help="Comma-separated volume thresholds to compare (e.g. 1.0,1.2,1.5,2.0)",
        )
        args = parser.parse_args()

        if args.assets:
            assets = [a.strip() for a in args.assets.split(",") if a.strip()]
        else:
            assets = settings.crypto_symbols

        if args.sweep_vol:
            vol_thresholds = [float(v.strip()) for v in args.sweep_vol.split(",") if v.strip()]
            _run_backtest_sweep(
                assets=assets,
                days=args.days,
                risk=args.risk,
                fee=args.fee,
                slippage=args.slippage,
                vol_thresholds=vol_thresholds,
            )
            return

        _run_backtest(
            assets=assets,
            days=args.days,
            risk=args.risk,
            fee=args.fee,
            slippage=args.slippage,
            min_vol=args.min_vol,
        )
        return

    parser = argparse.ArgumentParser(description="Run the jc-trading-ai Intraday Signal Agent")
    parser.add_argument("--once", action="store_true", help="Run a single scan cycle and exit")
    args = parser.parse_args()
    _run_live(once=args.once)

if __name__ == "__main__":
    main()
