# jc-trading-ai

[![CI](https://github.com/je0rge/jc-trading-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/je0rge/jc-trading-ai/actions/workflows/ci.yml)
[![Scheduled Intraday Scan](https://github.com/je0rge/jc-trading-ai/actions/workflows/schedule.yml/badge.svg)](https://github.com/je0rge/jc-trading-ai/actions/workflows/schedule.yml)
[![Daily Market Digest](https://github.com/je0rge/jc-trading-ai/actions/workflows/digest.yml/badge.svg)](https://github.com/je0rge/jc-trading-ai/actions/workflows/digest.yml)
[![Weekly Strategy Health Check](https://github.com/je0rge/jc-trading-ai/actions/workflows/weekly.yml/badge.svg)](https://github.com/je0rge/jc-trading-ai/actions/workflows/weekly.yml)

An intraday quantitative crypto scanner, portfolio exit monitor, and Telegram alert agent built with **LangGraph**, **Google Gemini (`gemini-2.5-flash`)**, and **CCXT** (Kraken + Bybit fallback).

Every 15 minutes, it syncs your open positions from Telegram, monitors your holdings for stop-loss/take-profit/trend-flip exits, scans your pinned crypto watchlist plus the **top 15 highest-volume `/USDT` pairs**, and sends actionable trade setups with clickable 15-minute TradingView chart links to Telegram.

> 📖 **Reference Guides:** See [TRADING_GUIDE.md](TRADING_GUIDE.md) for indicator formulas & risk math, and [ALERTS_GUIDE.md](ALERTS_GUIDE.md) for examples of every Telegram message.

---

## Features

* **Telegram-Controlled Holdings Tracker:** Log open trades directly from Telegram using `/buy`, `/sell`, and `/positions`, persisted in **Upstash Redis** (with local JSON fallback).
* **Automated Position Exit Alerts:** Monitors open holdings every 15 minutes and alerts you when price hits stop-loss, reaches take-profit, or when the `1h` trend flips bearish below `EMA 21`.
* **Dynamic Top-Volume Crypto Screener:** Combines your pinned `CRYPTO_WATCHLIST` with the top 15 liquid `/USDT` pairs by 24-hour volume (automatically excluding stablecoin peg pairs like `USDC/USDT`).
* **Multi-Timeframe LangGraph Pipeline (`scan -> evaluate -> notify`):** Deterministic Python math filters setups before invoking Gemini, saving free-tier quota and preventing hallucinations.
* **Automatic Rate-Limit Fallback:** Includes gentle request pacing and falls back seamlessly to deterministic rule-based alerts if Gemini hits a free-tier rate limit (`429`) or API outage.
* **Geo-Resilient Exchange Feeds:** Pulls 24/7 crypto candles from **Kraken** with automatic **Bybit** fallback so free cloud runners never hit regional geo-blocks.
* **Volume Confirmation Filter:** Blocks low-liquidity chop by requiring 15m volume $\ge 1.2\times$ the 20-bar volume moving average.
* **Built-In Historical Backtester:** Simulates win rate, profit factor, taker fee/slippage drag, max drawdown, and multi-threshold volume sweeps (`--sweep-vol`) with zero LLM calls.
* **Daily Crypto Digest:** Sends a daily recap at **8:00 AM PHT (`00:00 UTC`)** featuring your open holdings & unrealized PnL %, pinned watchlist, and the top 5 24h volume movers.
* **Automatic Position-Size Calculator:** Computes the exact coin quantity and USDT order size (`1R` risk model, capped at 100% of spot balance) inside every Telegram alert when `ACCOUNT_BALANCE` is set.
* **Coins.ph Spot Auto-Execution (Opt-In):** Optionally executes `HIGH`-confidence `BUY` signals on Coins.ph Spot via CCXT, places resting Take-Profit limit sell orders, and cancels/market-sells automatically on Stop-Loss exits (includes Dry-Run mode and strict USDT caps).

---

## Quickstart

### 1. Install Locally
```bash
git clone <your-repo-url> jc-trading-ai
cd jc-trading-ai
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

### 2. Configure Environment Variables
```bash
cp .env.example .env
```
Edit `.env` and fill in your free **Google AI Studio (`GEMINI_API_KEY`)**, **Telegram**, and **Upstash Redis** credentials (see the [Environment Variables](#environment-variables) table below).

### 3. Verify Telegram Delivery
Send a sample formatted alert with a live TradingView chart link to confirm your bot token and chat ID work:
```bash
jc-trading-ai test-alert
```

---

## Telegram Bot Setup

Before running `jc-trading-ai`, create your personal Telegram bot and get your chat ID:

1. **Create a Bot via `@BotFather`:**
   * Open Telegram and search for **`@BotFather`** (verified blue checkmark).
   * Send `/newbot`, give your bot a display name (e.g., `JC Crypto Scanner`), and choose a unique username ending in `bot` (e.g., `jc_crypto_alerts_bot`).
   * Copy the **HTTP API Token** (`123456789:ABC...`) — this is your **`TELEGRAM_BOT_TOKEN`**.
2. **Start a Chat with Your New Bot:**
   * Tap the `t.me/<your_bot_username>` link `@BotFather` gives you and click **Start** (or send `/start`). *(Bots cannot message you first until you initiate the chat.)*
3. **Get Your Numeric `TELEGRAM_CHAT_ID`:**
   * Search for **`@userinfobot`** (or `@RawDataBot`) in Telegram and send `/start`.
   * Copy the numeric **`Id`** value (e.g., `987654321`) — this is your **`TELEGRAM_CHAT_ID`**.
4. **Save & Verify:**
   * Paste both values into your `.env` file (and **GitHub Repository Secrets** for cloud runs), then run:
     ```bash
     jc-trading-ai test-alert
     ```
   * Confirm that a sample `BUY ALERT` with a clickable TradingView chart link arrives in your Telegram chat.
5. **Register Telegram `/` Autocomplete Menu *(Optional)*:**
   * Message **`@BotFather`** → send `/setcommands` → select your bot, and paste:
     ```text
     buy - Track a position (/buy SOL/USDT 185.50 [QTY] [SL] [TP])
     sell - Close or partially sell (/sell SOL/USDT [EXIT] [QTY])
     positions - View live holdings, portfolio value & PnL (\$ / ₱)
     status - Check scanner heartbeat, watchlist & auto-trade mode
     help - Show all command formats and examples
     ```
   * Reopen your bot chat in Telegram to see the blue **Menu** button and `/` command autocomplete.

---

## Telegram Bot Commands

Message your bot directly in Telegram anytime to manage your open holdings. Commands are processed on the next 15-minute scan cycle (or immediately when running `jc-trading-ai --once`) and are restricted strictly to your configured `TELEGRAM_CHAT_ID`.

| Command | Example | Description |
| :--- | :--- | :--- |
| `/buy <PAIR> <ENTRY>` | `/buy SOL/USDT 185.50` | Tracks an open long position (percentage PnL only) with automatic `1.5x ATR` stop-loss and `2.5x ATR` take-profit levels. |
| `/buy <PAIR> <ENTRY> <QTY>` | `/buy SOL/USDT 185.50 5.5` | Tracks an open position with exact coin quantity (`5.5 SOL`) for live dollar (`$`) and peso (`₱`) PnL tracking and auto ATR SL/TP. |
| `/buy <PAIR> <ENTRY> <SL> <TP>` | `/buy BTC/USDT 94500 92000 99500` | Tracks an open position (percentage PnL only) with custom stop-loss and take-profit prices. |
| `/buy <PAIR> <ENTRY> <QTY> <SL> <TP>` | `/buy SOL/USDT 185.50 5.5 182.80 190.00` | Tracks an open position with exact coin quantity and custom SL/TP prices. |
| `/positions` | `/positions` | Replies with all open positions, live prices, unrealized `%`, `$`, and `₱` PnL, total portfolio value, and SL/TP levels. |
| `/sell <PAIR> [EXIT_PRICE]` | `/sell SOL/USDT 190.00` | Closes the entire position (using `EXIT_PRICE` or live price if omitted), logs `%`, `$`, and `₱` realized PnL, and stops exit monitoring. |
| `/sell <PAIR> <EXIT_PRICE> <QTY>` | `/sell SOL/USDT 190.00 2.5` | **Partial sell:** Locks in realized `%`, `$`, and `₱` PnL on `2.5 SOL` while keeping the remaining `3.0 SOL` open and monitored. |
| `/status` | `/status` | Checks scanner heartbeat, active open holdings count, Coins.ph auto-trade mode, state storage, and pinned watchlist. |
| `/help` | `/help` | Replies with an interactive cheat sheet of all `/buy`, `/sell`, and `/positions` command formats. |

### How Position Exit Alerts Work
While a pair is tracked in your open holdings:
* **No Duplicate BUY Spam:** The market scanner skips issuing new `BUY` alerts for pairs you already hold.
* **Exit & Risk Triggers:** Every 15 minutes, the bot checks your open positions and sends a `SELL` alert (subject to `ALERT_COOLDOWN_MINUTES`) if:
  1. **Stop-Loss Hit:** Current price drops to or below your `stop_loss`.
  2. **Take-Profit Reached:** Current price rises to or above your `take_profit`.
  3. **Trend Breakdown Warning:** Current price closes below the `1h EMA 21` while `15m EMA 9 < EMA 21`.

---

## CLI Command Reference

### 1. Live Intraday Crypto Scanner
```bash
# Run a single scan cycle immediately and exit (ideal for cron / GitHub Actions)
jc-trading-ai --once

# Run continuously as a background scheduler (1 min after every 15m close: :01, :16, :31, :46)
jc-trading-ai
```

### 2. Historical 15m Backtester (`backtest`)
Replays the exact `15m` EMA 9/21 + `1h` EMA 21 trend filter and volume rules over historical crypto candles with ATR-based stops (`1.5x ATR`) and targets (`2.5x ATR`), accounting for round-trip exchange fees and slippage.

```bash
# Backtest your pinned CRYPTO_WATCHLIST over the last 14 days
jc-trading-ai backtest

# Backtest specific pairs with custom lookback, risk %, and exchange friction
jc-trading-ai backtest --assets BTC/USDT,ETH/USDT,SOL/USDT --days 10 --risk 1.5 --fee 0.10 --slippage 0.02

# Test a single custom volume confirmation threshold
jc-trading-ai backtest --assets BTC/USDT,SOL/USDT --days 14 --min-vol 1.5

# Compare multiple volume thresholds side-by-side in one table (fetches data once per pair)
jc-trading-ai backtest --assets BTC/USDT,ETH/USDT,SOL/USDT --days 10 --sweep-vol 1.0,1.2,1.5,2.0
```

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--assets` | `CRYPTO_WATCHLIST` | Comma-separated crypto pairs (`BTC/USDT,ETH/USDT,SOL/USDT`). |
| `--days` | `14` | Number of past days of 15m and 1h candles to simulate. |
| `--risk` | `1.0` | Percentage of account equity risked per trade (`1R`). |
| `--fee` | `0.10` | Exchange taker/maker fee percentage **per side**. |
| `--slippage` | `0.02` | Estimated execution slippage percentage **per side**. |
| `--min-vol` | `MIN_VOLUME_RATIO` (`1.2`) | Minimum ratio of entry candle volume to 20-bar volume SMA. |
| `--sweep-vol` | `None` | Comma-separated list of volume ratios (e.g., `1.0,1.2,1.5,2.0`) to benchmark together. |

### 3. Daily Crypto Digest (`digest`)
Syncs any pending `/buy` or `/sell` commands, calculates unrealized PnL % on your open holdings, fetches 24-hour price changes and indicators across your pinned watchlist and top 5 volume movers, summarizes takeaways with Gemini, and sends the morning briefing to Telegram.

```bash
jc-trading-ai digest
```

### 4. Alert Template Tester (`test-alert`)
Sends a sample `BUY` or `SELL` alert using your configured `ALERT_TEMPLATE` and TradingView link without triggering or affecting cooldown timers.

```bash
# Preview default BTC/USDT BUY alert
jc-trading-ai test-alert

# Preview a specific crypto pair and direction
jc-trading-ai test-alert --asset SOL/USDT --action SELL
```

### 5. Weekly Strategy & Health Report (`weekly-report`)
Checks scanner heartbeat freshness, verifies live Kraken/Bybit API connectivity, and summarizes your last 7 days of closed trades (win rate, average PnL %, and best/worst trade) to Telegram.

```bash
jc-trading-ai weekly-report
```

### 6. Coins.ph Spot API Connection Check (`check-coinsph`)
Verifies your `COINSPH_API_KEY` and `COINSPH_API_SECRET`, tests IP whitelist access against Coins.ph Spot, displays your free USDT and non-zero crypto balances, and checks which pairs in your `CRYPTO_WATCHLIST` are supported on Coins.ph.

```bash
jc-trading-ai check-coinsph
```

---

## Environment Variables

Configure these in `.env` (for local/Docker runs) or **GitHub Repository Secrets** (for GitHub Actions):

| Variable | Required | Default                      | Description                                                                                                                                                                                                      |
| :--- | :--- |:-----------------------------|:-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `GEMINI_API_KEY` | **Yes** | —                            | Free Google AI Studio API key (`AIza...`) used by the LangGraph setup evaluator and daily digest.                                                                                                                |
| `TELEGRAM_BOT_TOKEN` | **Yes** | —                            | HTTP API token from `@BotFather`.                                                                                                                                                                                |
| `TELEGRAM_CHAT_ID` | **Yes** | —                            | Authorized Telegram user or group chat ID for alerts and `/buy` `/sell` commands.                                                                                                                                |
| `GEMINI_MODEL` | No | `gemini-2.5-flash`           | Gemini model used for structured signal validation and digest summaries.                                                                                                                                         |
| `CRYPTO_WATCHLIST` | No | `BTC/USDT,ETH/USDT,SOL/USDT` | Pinned crypto pairs always included in every scan and daily digest.                                                                                                                                              |
| `TOP_CRYPTO_VOLUME_LIMIT` | No | `15`                         | Number of top-volume `/USDT` pairs dynamically added to every scan (set `0` to scan pinned pairs only).                                                                                                          |
| `ALERT_COOLDOWN_MINUTES` | No | `60`                         | Minimum minutes between alerts for the same pair.                                                                                                                                                                |
| `MIN_VOLUME_RATIO` | No | `1.2`                        | Minimum `Volume / 20-bar Volume SMA` multiplier required to trigger a setup.                                                                                                                                     |
| `UPSTASH_REDIS_REST_URL` | No | `None`                       | Upstash Redis REST URL for persistent cooldowns and `/buy` `/sell` holdings across stateless runs.                                                                                                               |
| `UPSTASH_REDIS_REST_TOKEN` | No | `None`                       | Upstash Redis REST bearer token.                                                                                                                                                                                 |
| `TRADINGVIEW_CRYPTO_EXCHANGE` | No | `KRAKEN`                     | Exchange prefix used when generating TradingView crypto chart URLs.                                                                                                                                              |
| `ALERT_TEMPLATE` | No | Built-in Markdown template   | Custom Telegram message template. Supports `{emoji}`, `{action}`, `{asset}`, `{confidence}`, `{entry_price}`, `{stop_loss}`, `{take_profit}`, `{rr_ratio}`, `{reasoning}`, and `{chart_url}`.                    |
| `ACCOUNT_BALANCE` | No | `None`                       | Optional total trading balance in USDT (e.g., 1000). When set, adds a calculated position-size line to every trade alert.                                                                                        |
| `RISK_PER_TRADE_PCT` | No | `1.0`                        | Percentage of ACCOUNT_BALANCE risked per trade (1R) when calculating position size.                                                                                                                              |
| `ALERT_TEMPLATE` | No | Built-in Markdown template   | Custom Telegram message template. Supports `{emoji}`, `{action}`, `{asset}`, `{confidence}`, `{entry_price}`, `{stop_loss}`, `{take_profit}`, `{rr_ratio}`, `{position_size}`, `{reasoning}`, and `{chart_url}`. |
| `COINSPH_API_KEY` | No | `None`                       | Coins.ph Spot API key (enable Spot Trade only; keep Withdrawals disabled).                                                                                                                                       |
| `COINSPH_API_SECRET` | No | `None`                       | Coins.ph Spot API secret key.                                                                                                                                                                                    |
| `AUTO_TRADE_ENABLED` | No | `false`                      | Master switch for Coins.ph Spot auto-execution (`true` / `false`).                                                                                                                                      |
| `AUTO_TRADE_DRY_RUN` | No | `true`                       | Simulates orders in logs without spending real USDT when `true`.                                                                                                                                       |
| `MAX_TRADE_USDT` | No | `25.0`                       | Maximum USDT order size per automated trade.                                                                                                                                     |
| `MAX_OPEN_POSITIONS` | No | `3`                          | Maximum simultaneous open positions allowed before blocking new auto-buys.                                                                                                                                       |
| `SPOT_FEE_PCT` | No | `0.25` | Per-side Coins.ph Spot trading fee `%` (`0.25` = `0.50%` round-trip); skips trades where net Take-Profit after fees is `< +0.30%` and deducts fees in weekly reports. |

---

## Deployment

### Option A: Free Serverless Hosting via GitHub Actions (Recommended)

This repository includes automated workflows in `.github/workflows/`:
* **`schedule.yml`:** Runs `jc-trading-ai --once` every 15 minutes (`1,16,31,46 * * * *`).
* **`digest.yml`:** Runs `jc-trading-ai digest` daily at `00:00 UTC` (`8:00 AM PHT`).
* **`weekly.yml`:** Runs `jc-trading-ai weekly-report` every Sunday at `12:00 UTC` (`8:00 PM PHT`).
* **`keepalive.yml`:** Pushes a monthly empty commit (`0 0 1 * *`) so GitHub never auto-pauses your scheduled workflows after 60 days.
* **`ci.yml`:** Runs `pytest` across Python 3.11 and 3.12 on every push.

#### One-Time GitHub Setup Checklist
1. **Add Required Repository Secrets** (**Settings → Secrets and variables → Actions → New repository secret**):
   * [ ] `GEMINI_API_KEY` — Your free Google AI Studio key (`AIza...`)
   * [ ] `TELEGRAM_BOT_TOKEN` — Your `@BotFather` HTTP API token
   * [ ] `TELEGRAM_CHAT_ID` — Your Telegram user or group chat ID
2. **Add Optional Repository Secrets** *(recommended for persistent cooldowns, `/buy` `/sell` holdings, and position sizing)*:
   * [ ] `UPSTASH_REDIS_REST_URL` — Upstash Redis REST endpoint
   * [ ] `UPSTASH_REDIS_REST_TOKEN` — Upstash Redis REST bearer token
   * [ ] `ACCOUNT_BALANCE` — Total trading balance in USDT (e.g., `1000`)
   * [ ] `RISK_PER_TRADE_PCT` — Risk percentage per trade (e.g., `1.0`)
3. **Enable Workflow Write Permissions** *(required for `keepalive.yml`)*:
   * [ ] Open **Settings → Actions → General → Workflow permissions**
   * [ ] Select **Read and write permissions** and click **Save**
4. **Verify Workflows:**
   * [ ] Open the **Actions** tab and trigger **Scheduled Intraday Scan** once via **Run workflow** to confirm end-to-end execution

### Option B: 24/7 Docker Container on a VPS
```bash
cp .env.example .env
# Fill in your credentials in .env
docker compose up -d --build
docker compose logs -f
```

### Option C: 24/7 Ubuntu VPS / AWS EC2 (Static IP + Crontab)
Recommended when enabling live Coins.ph Spot auto-execution (`AUTO_TRADE_DRY_RUN=false`), which requires whitelisting a permanent static IP (such as an AWS Elastic IP in Singapore `ap-southeast-1`).

1. **Install & Configure on Ubuntu:**
   ```bash
   sudo apt update && sudo apt install -y python3-pip python3-venv git
   sudo timedatectl set-timezone Asia/Manila

   git clone https://github.com<YOUR_GITHUB_USERNAME>/jc-trading-ai.git
   cd jc-trading-ai
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -e .

   cp .env.example .env
   nano .env  # Add API keys, Upstash Redis, and Coins.ph Spot settings
   ```

2. **Schedule 24/7 Crontab Jobs (`crontab -e`):**
   ```cron
   1,16,31,46 * * * * cd /home/ubuntu/jc-trading-ai && /home/ubuntu/jc-trading-ai/.venv/bin/jc-trading-ai >> /home/ubuntu/jc-trading-ai/scanner.log 2>&1
   0 8 * * * cd /home/ubuntu/jc-trading-ai && /home/ubuntu/jc-trading-ai/.venv/bin/jc-trading-ai digest >> /home/ubuntu/jc-trading-ai/digest.log 2>&1
   0 20 * * 0 cd /home/ubuntu/jc-trading-ai && /home/ubuntu/jc-trading-ai/.venv/bin/jc-trading-ai weekly-report >> /home/ubuntu/jc-trading-ai/weekly.log 2>&1
   ```

3. **One-Command Updates (`update.sh`):**
   Pull new changes from GitHub, reinstall dependencies, and verify your Coins.ph connection in one step:
   ```bash
   ~/jc-trading-ai/update.sh
   ```

4. **Automatic Log Rotation (`logrotate`):**
   Keep `scanner.log`, `digest.log`, and `weekly.log` small automatically by creating `/etc/logrotate.d/jc-trading-ai`:
   ```bash
   sudo tee /etc/logrotate.d/jc-trading-ai > /dev/null <<'EOF'
   /home/ubuntu/jc-trading-ai/*.log {
       weekly
       rotate 4
       maxsize 5M
       missingok
       notifempty
       compress
       delaycompress
       copytruncate
       su ubuntu ubuntu
   }
   EOF
   ```
   Verify anytime with `sudo logrotate -d /etc/logrotate.d/jc-trading-ai`.

### Coins.ph Spot Auto-Execution Requirements (Important)
* **Static IP Whitelisting:** Coins.ph requires whitelisting 1–5 static IP addresses when creating a Spot Trade API key. Because GitHub Actions runners use dynamic IPs that change every run, **live auto-execution (`AUTO_TRADE_DRY_RUN=false`) must be hosted on a static-IP VPS or home machine** (using Option B: Docker) with that IP whitelisted in Coins.ph API Management.
* **Safe Rollout:** Always test with `AUTO_TRADE_ENABLED=false` and `AUTO_TRADE_DRY_RUN=true` first to verify order sizing and logs before enabling live orders.
* **Safe Rollout:** Run `jc-trading-ai check-coinsph` first to confirm authentication and IP whitelist access, test with `AUTO_TRADE_ENABLED=true` and `AUTO_TRADE_DRY_RUN=true` to verify simulated fills in `/positions`, and complete the [**Live Trading Pre-Flight Checklist**](LIVE_TRADING_CHECKLIST.md) before enabling live orders (`AUTO_TRADE_DRY_RUN=false`).
* **`SPOT_FEE_PCT`:** Per-side Spot trading fee percentage (default: `0.25`, meaning `0.50%` round-trip). Used by the auto-executor to skip setups whose `2.5x ATR` Take-Profit leaves less than `+0.30%` net gain after round-trip fees, and deducted from weekly closed-trade PnL reports.

---

## Running Tests

```bash
pytest -v
```

---

## Disclaimer

This software is provided for educational, research, and informational purposes only and does not constitute financial or investment advice. Cryptocurrency trading involves substantial risk; always verify signals, order book liquidity, and risk parameters before placing live trades.
