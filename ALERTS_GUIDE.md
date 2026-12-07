# Telegram Alert Messages Reference Guide

A complete reference explaining every Telegram message sent by **`jc-trading-ai`**, what triggers it, and how to act on it.

---

## 1. New Intraday Trade Alerts

Sent during the 15-minute scan (`:01, :16, :31, :46`) when a crypto pair triggers a `15m` momentum signal with $\ge 1.2\times$ volume confirmation and passes trend validation.

### A. Bullish Setup (`🟢 BUY ALERT`)
> 🟢 **BUY ALERT: SOL/USDT** (HIGH)
> • **Entry:** `185.50`
> • **Stop Loss:** `182.80`
> • **Take Profit:** `190.00`
> • **R:R Ratio:** `1:1.67`
> • **Size (1.0% risk = `$10.00 / ₱580.00`):** `3.7037 SOL` (`$687.04 / ₱39,848.15`)
> • **Setup:** 15m bullish EMA 9/21 crossover confirmed with 1.45x volume above 1h EMA 21.
> 📈 [Open 15m TradingView Chart](https://tradingview.com)

* **Trigger:** `15m EMA 9` crossed above `15m EMA 21` (or `15m RSI` bounced from oversold `< 32`) with volume $\ge 1.2\times$ the 20-bar average, while `Price > 1h EMA 21`.
* **Action:** Verify the `15m` TradingView chart, place a buy/long order if price is still near `Entry`, set your stop-loss at `182.80` and take-profit at `190.00`, and reply `/buy SOL/USDT 185.50 182.80 190.00` to track it.

### B. Bearish Setup (`🔴 SELL ALERT`)
> 🔴 **SELL ALERT: ETH/USDT** (MEDIUM)
> • **Entry:** `3240.00`
> • **Stop Loss:** `3285.00`
> • **Take Profit:** `3165.00`
> • **R:R Ratio:** `1:1.67`
> • **Setup:** 15m bearish EMA 9/21 crossover confirmed with 1.38x volume below 1h EMA 21.
> 📈 [Open 15m TradingView Chart](https://tradingview.com)

* **Trigger:** `15m EMA 9` crossed below `15m EMA 21` (or `15m RSI` rejected from overbought `> 68`) with volume $\ge 1.2\times$, while `Price < 1h EMA 21`.
* **Action:** If trading futures/margin, this is a short setup; if trading spot only, treat it as a warning to stay in cash/USDT until the `1h` trend recovers.

### C. Rate-Limit Fallback Alert (`[Fallback Mode]`)
> 🟢 **BUY ALERT: BTC/USDT** (MEDIUM)
> • **Entry:** `95200.00`
> • **Stop Loss:** `94450.00`
> • **Take Profit:** `96450.00`
> • **R:R Ratio:** `1:1.67`
> • **Setup:** [Fallback Mode] Bullish EMA 9/21 cross (1.32x vol) aligned above 1h EMA 21.
> 📈 [Open 15m TradingView Chart](https://tradingview.com)

* **Trigger:** Google Gemini temporarily hit a free-tier rate limit (`429`) or network timeout, so the deterministic Python engine calculated the exact same `15m + 1h` rules and `1.5x / 2.5x ATR` levels automatically.
* **Action:** Treat it identically to a normal alert—all math, volume filters, and `1h` trend checks still passed.

### D. How the `• Size` Line Is Calculated
When `ACCOUNT_BALANCE` (e.g., `1000`) and `RISK_PER_TRADE_PCT` (e.g., `1.0`) are configured in `.env` or GitHub Secrets:

* **Standard 1R Calculation:** Computes `Risk USDT = ACCOUNT_BALANCE × (RISK_PER_TRADE_PCT / 100)` and divides by `|Entry - Stop Loss|` so hitting your stop-loss loses only your target risk amount (`$10.00 / ₱580.00` in the example above, converted using the live Coins.ph `USDT/PHP` rate).
* **Spot Balance Cap (`capped`):** If a very tight ATR stop would require buying more than 100% of your `ACCOUNT_BALANCE`, the calculator automatically caps the order at `100%` of your balance and displays the reduced actual dollar and peso risk.
* **Hidden When Unset or Exiting:** If `ACCOUNT_BALANCE` is not set—or when the alert is a `HOLDING EXIT` / `HOLDING WARNING` for an existing trade—the `• Size` line is omitted automatically.

---

## 2. Open Position Exit & Risk Alerts

Sent when you have logged an open trade using `/buy` and the 15-minute monitor detects an exit or breakdown condition.

### A. Take-Profit Reached (`HOLDING EXIT`)
> 🔴 **SELL ALERT: SOL/USDT** (HIGH)
> • **Entry:** `190.20`
> • **Stop Loss:** `182.80`
> • **Take Profit:** `190.00`
> • **R:R Ratio:** `1:0.03`
> • **Setup:** HOLDING EXIT: Take-profit `190.00` reached (PnL: +2.53% from `185.50`).
> 📈 [Open 15m TradingView Chart](https://tradingview.com)

* **What it means:** Current market price (`190.20`) hit or exceeded your target (`190.00`).
* **Action:** Close your position (or trail your stop-loss up to lock in gains), then send `/sell SOL/USDT` so the bot stops monitoring it.

### B. Stop-Loss Hit (`HOLDING EXIT`)
> 🔴 **SELL ALERT: SOL/USDT** (HIGH)
> • **Entry:** `182.50`
> • **Stop Loss:** `182.80`
> • **Take Profit:** `190.00`
> • **R:R Ratio:** `1:25.0`
> • **Setup:** HOLDING EXIT: Stop-loss `182.80` hit (PnL: -1.62% from `185.50`).
> 📈 [Open 15m TradingView Chart](https://tradingview.com)

* **What it means:** Current price (`182.50`) dropped at or below your invalidation level (`182.80`).
* **Action:** Ensure your exchange stop-loss executed and send `/sell SOL/USDT` to clear the closed trade from your tracker.

### C. Early Trend Breakdown Warning (`HOLDING WARNING`)
> 🔴 **SELL ALERT: SOL/USDT** (MEDIUM)
> • **Entry:** `184.10`
> • **Stop Loss:** `182.80`
> • **Take Profit:** `190.00`
> • **R:R Ratio:** `1:4.54`
> • **Setup:** HOLDING WARNING: 1h trend flipped bearish below EMA 21 (`184.90`) with 15m bearish momentum (PnL: -0.75% from `185.50`).
> 📈 [Open 15m TradingView Chart](https://tradingview.com)

* **What it means:** Neither Stop-Loss nor Take-Profit has hit yet, **but** the `1h` uptrend has broken down (`Price < 1h EMA 21`) while `15m EMA 9 < EMA 21`.
* **Action:** Decide whether to exit early at a smaller loss (or smaller profit) before price reaches your full Stop-Loss.

---

## 3. Daily Morning Crypto Digest

Sent automatically every day at **8:00 AM PHT (`00:00 UTC`)** via `jc-trading-ai digest`, even on quiet days with zero intraday triggers.

> 📊 **DAILY CRYPTO DIGEST**
>
> 💼 **Open Holdings:**
> 🟢 **SOL/USDT** (`5.5`): `188.20` (+1.46% / `+$14.85 / +₱861.30` vs `185.50`) | SL `182.80` / TP `190.00`
> 📦 **Total Portfolio Value:** `$1,035.10 / ₱60,035.80`
> 💰 **Total Unrealized PnL:** `+$14.85 / +₱861.30`
>
> 📌 **Pinned Watchlist:**
> 🟢 **BTC/USDT**: `95,420.00` (+2.15%) | 1h: **BULLISH** | RSI: `58.4` | Vol: `1.28x`
> 🟢 **ETH/USDT**: `3,310.50` (+1.42%) | 1h: **BULLISH** | RSI: `55.1` | Vol: `1.15x`
> 🟢 **SOL/USDT**: `188.20` (+3.60%) | 1h: **BULLISH** | RSI: `61.8` | Vol: `1.45x`
>
> 🔥 **Top-Volume Movers (24h):**
> 🟢 **XRP/USDT**: `2.45` (+11.80%) | 1h: **BULLISH** | RSI: `71.2` | Vol: `2.10x`
> 🔴 **DOGE/USDT**: `0.38` (-5.40%) | 1h: **BEARISH** | RSI: `39.5` | Vol: `1.65x`
>
> 🧠 **AI Takeaways:**
> • Your SOL/USDT holding (+1.46%) is trending cleanly toward your 190.00 take-profit target.
> • XRP/USDT leads 24h momentum (+11.80% on 2.1x volume), though 1h RSI is approaching overbought.

* **Note:** If Gemini is rate-limited at `00:00 UTC`, the digest still delivers all live prices, PnL %, trends, and RSI numbers with a note that the AI summary was temporarily skipped.

---

## 4. Weekly Strategy & Health Report

Sent automatically every **Sunday at 8:00 PM PHT (`12:00 UTC`)** via `jc-trading-ai weekly-report` to verify your scanner is healthy and summarize closed trade performance over the past 7 days.

> 🗓️ **WEEKLY STRATEGY & HEALTH REPORT (7D)**
>
> 🩺 **System Health:**
> • **Scanner:** ✅ Active (last scan 5m ago)
> • **Market Data:** ✅ Kraken/Bybit feed healthy
> • **Open Holdings:** `1` active
>
> 📈 **Closed Trades Summary (7d):**
> • **Closed Trades:** `4` (`3W` / `1L`)
> • **Win Rate:** `75.0%`
> • **Avg Return / Trade:** `+1.85%`
> • **Net Realized PnL (4 sized):** `+$68.40`
> • **Best Trade:** `SOL/USDT` (`+4.10%` / `+$41.00`)
> • **Worst Trade:** `ETH/USDT` (`-1.45%` / `-$14.50`)

* **Note on Dollar PnL:** The **Net Realized PnL** line and dollar figures next to Best/Worst Trade appear automatically whenever you log your `/buy` trades with a coin quantity (e.g., `/buy SOL/USDT 185.50 5.5`).
* **What to watch:** If **Scanner** ever says `⚠️ Delayed`, check your GitHub Actions tab to ensure scheduled workflows haven't been paused after 60 days of repository inactivity.

---

## 5. Bot Command Confirmation Replies

Replies sent after you message `/buy`, `/sell`, or `/positions` to your bot in Telegram (processed on the next 15-minute run):

| Command Sent | Bot Reply | Meaning |
| :--- | :--- | :--- |
| `/buy SOL/USDT 185.50` or `/buy SOL/USDT 185.50 5.5` | `✅ Tracked BUY: SOL/USDT` (with optional quantity, USDT value, and auto ATR SL/TP) | Position saved to Upstash Redis; exit monitoring is now active. |
| `/sell SOL/USDT` or `/sell SOL/USDT 190.00` | `🗑️ Closed Position: SOL/USDT` (with Entry → Exit and `%` / `$` Realized PnL) | Full position removed from tracking and logged to your 7-day weekly report history. |
| `/sell SOL/USDT 190.00 2.5` | `✂️ Partial SELL: SOL/USDT` (with Remaining qty and `%` / `$` Realized PnL) | Locks in profit on the sold portion while keeping the remaining balance tracked. |
| `/positions` | `💼 OPEN POSITIONS` (with per-coin `%` / `$` PnL and `💰 Total Unrealized PnL`) | Lists every active holding, live price, unrealized PnL, and SL/TP levels. |
| Invalid format | `⚠️ Usage: /buy BTC/USDT 95000 or /buy BTC/USDT 95000 0.05` | Command syntax had a typo; re-send with the pair and numeric entry price. |

---

## 6. Why an Alert Might Not Repeat (Cooldowns)

To prevent Telegram spam if price hovers around an indicator level across consecutive 15-minute candles, **`jc-trading-ai`** enforces a **`60-minute` cooldown (`ALERT_COOLDOWN_MINUTES`)** per crypto pair in Upstash Redis after sending any `BUY` or `SELL` alert. Once 60 minutes pass, the pair is eligible to alert again.
