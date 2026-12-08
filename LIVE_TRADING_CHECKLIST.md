# Coins.ph Spot Live Trading Pre-Flight Checklist

Complete these 6 checks before switching `AUTO_TRADE_DRY_RUN=false` on your AWS Singapore (`ap-southeast-1`) server.

---

## 1. Clear All `[DRY-RUN]` Paper Positions
- [ ] Send `/positions` in Telegram.
- [ ] If any `[DRY-RUN]` paper positions are still active, close them using `/sell <PAIR>` so your live portfolio starts completely clean.

## 2. Verify Duplicate GitHub Actions Workflows Are Disabled
- [ ] Open your GitHub repository → **Actions** tab.
- [ ] Confirm **`Scheduled Intraday Scan`**, **`Daily Market Digest`**, and **`Weekly Strategy Health Check`** are **Disabled** so only your AWS EC2 `crontab` runs them (preventing duplicate alerts or double orders).

## 3. Verify Coins.ph API Permissions, Elastic IP & Free USDT Balance
Run your one-command update and health check on your AWS server:

```bash
~/jc-trading-ai/update.sh
```

- [ ] **Connection Status:** Prints `[Coins.ph Connection OK]`.
- [ ] **Free USDT Balance:** Confirms your unlocked USDT balance is ready (e.g., `$25.00+` / `~₱1,450+`).
- [ ] **Watchlist Support:** Confirms your `CRYPTO_WATCHLIST` pairs are listed on Coins.ph Spot.
- [ ] **API Key Permissions:** Only **Enable Account** and **Enable Spot Trading** are checked on Coins.ph (**Enable Crypto Wallet / Withdrawals** remains unchecked).
- [ ] **Static IP Whitelist:** Your AWS Singapore Elastic IP is whitelisted on your Coins.ph API key.

## 4. Verify `$25–$30` Sizing & Live Flags in `.env`
Open `.env` on your AWS server (`nano ~/jc-trading-ai/.env`) and confirm these settings:

```env
ACCOUNT_BALANCE=25
RISK_PER_TRADE_PCT=1.5
AUTO_TRADE_ENABLED=true
AUTO_TRADE_DRY_RUN=false
MAX_TRADE_USDT=8.0
MAX_OPEN_POSITIONS=3
```

- [ ] Caps each live order at **`$8.00` USDT** (`~₱464`), allowing up to **3 concurrent positions** (`$24.00` max deployed) with buffer for fees.
- [ ] Risks `1.5%` (`$0.38` / `~₱22`) per `1.5x ATR` stop-loss.

## 5. Confirm Live Status via Telegram
- [ ] Send `/status` in Telegram.
- [ ] After the next 15-minute cycle (`:01`, `:16`, `:31`, or `:46` PHT), verify the bot replies with:
  - **Scanner:** `✅ Active (Xm ago)`
  - **Coins.ph Auto-Trade:** `🟢 LIVE (Max $8 | Max 3 pos)`

## 6. Verify Your First Live Order Execution
When your first `HIGH`-confidence `BUY` signal triggers:
- [ ] Confirm the Telegram alert includes **`Coins.ph Auto-Trade (LIVE): Filled BUY ...`**.
- [ ] Open the Coins.ph app and verify both the filled Spot buy and the **resting Take-Profit Limit Sell order** appear in your order history / open orders.
- [ ] Send `/positions` in Telegram to verify the live position is tracked with real-time `USDT / PHP (₱)` unrealized PnL.