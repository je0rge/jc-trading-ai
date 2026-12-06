# Trading Terms, Indicators & Formulas Guide

A plain-English reference for every technical indicator, risk formula, and alert field used by **`jc-trading-ai`**.

---

## 1. Quick Cheat Sheet

| Term | Timeframe | What It Measures | Bullish (`BUY`) Condition | Bearish (`SELL`) Condition |
| :--- | :--- | :--- | :--- | :--- |
| **EMA 9** | `15m` | Short-term momentum (last 9 bars / 2h 15m) | Crosses **above** `15m EMA 21` | Crosses **below** `15m EMA 21` |
| **EMA 21** | `15m` & `1h` | Medium-term trend baseline (last 21 bars) | Price is **above** `1h EMA 21` | Price is **below** `1h EMA 21` |
| **RSI 14** | `15m` & `1h` | Momentum speed & exhaustion (`0–100`) | Bouncing from oversold (`< 32`) | Rejecting from overbought (`> 68`) |
| **Volume Ratio** | `15m` | Current volume vs. 20-bar average | `>= 1.2x` (`Volume / VOL_SMA_20`) | `>= 1.2x` (`Volume / VOL_SMA_20`) |
| **ATR 14** | `15m` | Average price swing (volatility) over 14 bars | Sizes Stop-Loss & Take-Profit | Sizes Stop-Loss & Take-Profit |
| **R:R Ratio** | Trade Setup | Potential reward vs. potential risk | Default **`1 : 1.67`** | Default **`1 : 1.67`** |

---

## 2. Technical Indicators & How They Are Computed

### EMA (Exponential Moving Average)
An average of closing prices over the last $N$ candles that gives **more weight to recent prices**, allowing it to react faster to new momentum than a simple moving average (SMA).

**Formula:**

$$\text{EMA}_{\text{today}} = (\text{Close}_{\text{today}} \times k) + \bigl(\text{EMA}_{\text{yesterday}} \times (1 - k)\bigr)$$

where the smoothing multiplier $k = \frac{2}{N + 1}$.

* **How `jc-trading-ai` uses it:**
  1. **`15m EMA 9` vs. `15m EMA 21` (Entry Trigger):** Detects when short-term momentum (`EMA 9`) crosses over or under the medium-term baseline (`EMA 21`).
  2. **`1h EMA 21` (Higher-Timeframe Trend Filter):** Ensures you trade *with* the broader trend. `BUY` signals require `Price > 1h EMA 21`; `SELL` signals require `Price < 1h EMA 21`.

---

### RSI (Relative Strength Index — 14 Period)
A momentum oscillator ranging from **0 to 100** that compares the size of recent gains against recent losses over the last 14 candles.

**Formula:**

$$\text{RS} = \frac{\text{Average Gain (14)}}{\text{Average Loss (14)}}$$

$$\text{RSI} = 100 - \left(\frac{100}{1 + \text{RS}}\right)$$

* **Key Zones:**
  * **Below `30` (`< 32` trigger):** **Oversold** — selling pressure has been unusually steep and may be exhausted.
  * **`40 – 60`:** **Neutral / Healthy Trend** — normal directional movement.
  * **Above `70` (`> 68` trigger):** **Overbought** — buying pressure has been unusually steep and may pull back.
* **How `jc-trading-ai` uses it:** Flags extreme exhaustion zones on the `15m` chart and reports the `1h RSI` in your daily morning digest.

---

### Volume Confirmation Ratio (`VOL_SMA_20`)
Measures whether real market participation is backing up a price move, filtering out low-liquidity fakeouts.

**Formula:**

$$\text{Volume Ratio} = \frac{\text{Current 15m Candle Volume}}{\text{20-Bar Volume Simple Moving Average}}$$

* **How `jc-trading-ai` uses it:** By default (`MIN_VOLUME_RATIO=1.2`), a signal is **blocked** unless the trigger candle's volume is at least **20% higher (`1.2x`)** than the average of the previous 20 candles.

---

### ATR (Average True Range — 14 Period)
Measures **market volatility** (how much a coin typically swings per candle), independent of price direction.

**Formula:**

$$\text{TR} = \max\Bigl(\text{High} - \text{Low},\; |\text{High} - \text{Close}_{\text{prev}}|,\; |\text{Low} - \text{Close}_{\text{prev}}|\Bigr)$$

The **14-period ATR** smooths $\text{TR}$ over 14 candles using Wilder's moving average ($\alpha = \frac{1}{14}$).

* **How `jc-trading-ai` uses it:** Dynamically scales your Stop-Loss and Take-Profit distances so volatile altcoins (`SOL/USDT`) get wider breathing room than calmer pairs (`BTC/USDT`).

---

## 3. Risk Management Formulas

### PnL (Profit and Loss)
Measures how much money or percentage gain/loss a trade has generated relative to your entry price:

$$\text{PnL \%} = \left(\frac{\text{Current or Exit Price} - \text{Entry Price}}{\text{Entry Price}}\right) \times 100$$

$$\text{Dollar PnL} = (\text{Current or Exit Price} - \text{Entry Price}) \times \text{Coin Quantity}$$

* **Unrealized PnL (Paper Profit/Loss):** The floating gain or loss on a position you are **still holding** (shown in `/positions` and your daily morning digest).
* **Realized PnL (Locked-In Profit/Loss):** The final profit or loss **after you close the trade** via `/sell` (logged to your Sunday weekly report).

### Stop-Loss & Take-Profit Levels
Using the `15m` closing price ($\text{Entry}$) and `15m ATR 14` ($\text{ATR}$):

| Direction | Stop-Loss (`1.5x ATR`) | Take-Profit (`2.5x ATR`) |
| :--- | :--- | :--- |
| **`BUY` (Long)** | `Entry - (1.5 * ATR)` | `Entry + (2.5 * ATR)` |
| **`SELL` (Short)** | `Entry + (1.5 * ATR)` | `Entry - (2.5 * ATR)` |

### R:R Ratio (Risk-to-Reward Ratio)
Compares how much you risk if Stop-Loss hits against how much you gain if Take-Profit hits:

$$\text{R:R Ratio} = \frac{|\text{Take-Profit} - \text{Entry}|}{|\text{Entry} - \text{Stop-Loss}|}$$

* With default multipliers (`2.5 / 1.5`), every setup targets a **`1 : 1.67` R:R ratio**—meaning you only need to win **~38% of your trades** (before fees) to break even.

### Position Sizing Formula (1R Risk Model)
To ensure you never lose more than a fixed dollar amount on any single trade regardless of coin volatility:

$$\text{Position Size (in Coins)} = \frac{\text{Account Balance} \times \text{Risk \%}}{|\text{Entry} - \text{Stop-Loss}|}$$

* **Example:**
  * Account Balance = `$1,000`
  * Max Risk per Trade = `1%` (`$10`)
  * `SOL/USDT` Entry = `$200.00`, Stop-Loss = `$197.00` (Stop distance = `$3.00`)
  * `Position Size = $10 / $3.00 = 3.33 SOL` (`$666` notional order)
  * If Stop-Loss hits, you lose **`$10`**. If Take-Profit (`$205.00`) hits, you make **`$16.67`**.

---

## 4. Backtest Metrics Explained (`jc-trading-ai backtest`)

| Metric | Formula / Definition | What to Look For |
| :--- | :--- | :--- |
| **Win %** | `(Winning Trades / Total Trades) * 100` | Above **42–45%** with a `1:1.67` R:R is solid for trend-following. |
| **Profit Factor (PF)** | `Total Net Profit from Winners / Total Net Loss from Losers` | `< 1.0` loses money; **`> 1.3`** is healthy; **`> 1.8`** is strong. |
| **Gross %** | Total percentage return **before** trading fees and slippage. | Shows raw strategy edge before exchange costs. |
| **Fees %** | Total drag from round-trip exchange taker fees + slippage. | High fee drag means `15m` stops are too tight for that pair's fee tier. |
| **Net %** | `Gross % - Fees %` | Your realistic bottom-line return after execution costs. |
| **Max DD %** | Largest peak-to-trough percentage drop in account equity during the test. | Measures worst-case losing streak pain; keep under **10–15%**. |

---

## 5. 30-Second TradingView Chart Checklist

Before placing an order after receiving a Telegram alert, tap **Open 15m TradingView Chart** and check:

1. **No Chase Check:** Confirm the live exchange price is still close to `Entry` (within `~0.3%`). If price already surged halfway to `Take Profit`, skip the trade.
2. **Clear Path to Target:** Look left on the `15m` and `1h` charts for major support/resistance walls sitting *between* `Entry` and `Take Profit`.
3. **Clean Candle Body:** Confirm the signal candle closed strong with rising green/red volume bars rather than a long rejection wick.
4. **Log Your Trade:** If you enter the position, reply `/buy <PAIR> <ENTRY> <SL> <TP>` to your Telegram bot so it monitors your exit automatically.
