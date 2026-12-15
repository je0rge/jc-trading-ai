from unittest.mock import MagicMock
from jc_trading_ai import notifier
from jc_trading_ai.config import settings
from jc_trading_ai.schemas import IntradaySignal

def _sample_signal(asset: str = "BTC/USDT", action: str = "BUY") -> IntradaySignal:
    return IntradaySignal(
        asset=asset,
        action=action,
        confidence="HIGH",
        entry_price=65000.0,
        stop_loss=64200.0,
        take_profit=66500.0,
        reasoning="15m bullish EMA crossover aligned with 1h uptrend.",
    )

def test_first_alert_sends_and_activates_cooldown(mocker):
    mock_post = mocker.patch("jc_trading_ai.notifier.requests.post")
    mock_post.return_value = MagicMock()

    sig = _sample_signal("BTC/USDT")
    sent = notifier.send_telegram_alert(sig)

    assert sent is True
    assert mock_post.call_count == 1
    assert notifier.is_on_cooldown("BTC/USDT") is True

def test_duplicate_alert_blocked_within_cooldown(mocker):
    mock_post = mocker.patch("jc_trading_ai.notifier.requests.post")
    now = [1000.0]
    mocker.patch("jc_trading_ai.notifier.time.time", side_effect=lambda: now[0])

    sig = _sample_signal("ETH/USDT")

    assert notifier.send_telegram_alert(sig) is True
    now[0] += 30 * 60  # Advance 30 minutes (inside 60m cooldown)
    assert notifier.send_telegram_alert(sig) is False
    assert mock_post.call_count == 1

def test_alert_allowed_after_cooldown_expires(mocker):
    mock_post = mocker.patch("jc_trading_ai.notifier.requests.post")
    now = [1000.0]
    mocker.patch("jc_trading_ai.notifier.time.time", side_effect=lambda: now[0])

    sig = _sample_signal("NVDA")

    assert notifier.send_telegram_alert(sig) is True
    now[0] += (settings.alert_cooldown_minutes * 60) + 1.0  # Advance past cooldown
    assert notifier.send_telegram_alert(sig) is True
    assert mock_post.call_count == 2

def test_cooldown_is_tracked_per_asset(mocker):
    mock_post = mocker.patch("jc_trading_ai.notifier.requests.post")

    btc_sig = _sample_signal("BTC/USDT")
    sol_sig = _sample_signal("SOL/USDT")

    assert notifier.send_telegram_alert(btc_sig) is True
    assert notifier.send_telegram_alert(sol_sig) is True
    assert mock_post.call_count == 2

def test_upstash_redis_blocks_duplicate_across_ephemeral_runs(mocker):
    mocker.patch.object(settings, "upstash_redis_rest_url", "https://upstash.io")
    mocker.patch.object(settings, "upstash_redis_rest_token", "test-redis-token")

    # Simulate Upstash returning an active cooldown key ("1")
    mock_get = mocker.patch("jc_trading_ai.notifier.requests.get")
    mock_get.return_value.json.return_value = {"result": "1"}
    mock_post = mocker.patch("jc_trading_ai.notifier.requests.post")

    sig = _sample_signal("BTC/USDT")
    sent = notifier.send_telegram_alert(sig)

    assert sent is False
    assert mock_post.call_count == 0
    assert "/get/cooldown%3ABTC%2FUSDT" in mock_get.call_args[0][0]

def test_upstash_redis_records_ttl_on_new_alert(mocker):
    mocker.patch.object(settings, "upstash_redis_rest_url", "https://upstash.io")
    mocker.patch.object(settings, "upstash_redis_rest_token", "test-redis-token")

    mock_get = mocker.patch("jc_trading_ai.notifier.requests.get")
    mock_get.return_value.json.return_value = {"result": None}
    mock_post = mocker.patch("jc_trading_ai.notifier.requests.post")

    sig = _sample_signal("SOL/USDT")
    sent = notifier.send_telegram_alert(sig)

    assert sent is True
    assert mock_post.call_count == 1
    assert mock_get.call_count == 2
    set_url = mock_get.call_args_list[1][0][0]
    assert f"/set/cooldown%3ASOL%2FUSDT/1?EX={settings.alert_cooldown_minutes * 60}" in set_url

def test_format_alert_includes_tradingview_chart_url_and_rr():
    crypto_sig = _sample_signal("BTC/USDT", "BUY")
    crypto_msg = notifier.format_alert_message(crypto_sig)

    assert "/chart/?symbol=KRAKEN:BTCUSDT&interval=15" in crypto_msg
    assert "1:1.88" in crypto_msg

def test_custom_alert_template_override(mocker):
    mocker.patch.object(
        settings,
        "alert_template",
        "{action} {asset} @ {entry_price} | Chart: {chart_url}",
    )
    sig = _sample_signal("SOL/USDT", "BUY")
    msg = notifier.format_alert_message(sig)

    expected_url = notifier.build_tradingview_url("SOL/USDT")
    assert expected_url.endswith("/chart/?symbol=KRAKEN:SOLUSDT&interval=15")
    assert msg == f"BUY SOL/USDT @ 65000.0 | Chart: {expected_url}"

def test_bypass_cooldown_sends_without_recording_cooldown(mocker):
    mock_post = mocker.patch("jc_trading_ai.notifier.requests.post")
    sig = _sample_signal("BTC/USDT", "BUY")

    sent = notifier.send_telegram_alert(sig, bypass_cooldown=True)

    assert sent is True
    assert mock_post.call_count == 1
    assert notifier.is_on_cooldown("BTC/USDT") is False

def test_position_size_calculator_included_when_account_balance_set(mocker):
    mocker.patch.object(settings, "account_balance", 1000.0)
    mocker.patch.object(settings, "risk_per_trade_pct", 1.0)

    # Entry = 200.0, Stop = 197.0 (stop distance = 3.0); 1% of $1000 = $10 -> 3.3333 SOL ($666.67)
    sig = IntradaySignal(
        asset="SOL/USDT",
        action="BUY",
        confidence="HIGH",
        entry_price=200.0,
        stop_loss=197.0,
        take_profit=205.0,
        reasoning="15m bullish EMA crossover above 1h EMA 21.",
    )
    msg = notifier.format_alert_message(sig)

    assert (
               "<b>Size (1.0% risk = <code>$10.00 / ₱580.00</code>):</b> "
               "<code>3.3333 SOL</code> (<code>$666.67 / ₱38,666.67</code>)"
           ) in msg

def test_position_size_caps_at_account_balance_when_stop_is_very_tight(mocker):
    mocker.patch.object(settings, "account_balance", 1000.0)
    mocker.patch.object(settings, "risk_per_trade_pct", 2.0)

    # Very tight 0.5% stop ($1.00 on $200.00) -> uncapped notional would be $4,000, so cap at $1,000 (5.0000 SOL)
    sig = IntradaySignal(
        asset="SOL/USDT",
        action="BUY",
        confidence="HIGH",
        entry_price=200.0,
        stop_loss=199.0,
        take_profit=202.5,
        reasoning="Tight volatility breakout.",
    )
    msg = notifier.format_alert_message(sig)
    assert (
               "<code>5.0000 SOL</code> (<code>$1,000.00 / ₱58,000.00</code> | "
               "Risk <code>$5.00 / ₱290.00</code>)"
           ) in msg

def test_build_tradingview_url_falls_back_to_usd_or_coinbase_for_non_kraken_usdt_pairs(mocker):
    mocker.patch(
        "jc_trading_ai.notifier._get_kraken_pairs",
        return_value=frozenset({"BTC/USDT", "ETH/USDT", "SOL/USDT", "SLP/USD"}),
    )

    btc_url = notifier.build_tradingview_url("BTC/USDT")
    slp_url = notifier.build_tradingview_url("SLP/USDT")
    unlisted_url = notifier.build_tradingview_url("UNKNOWN/USDT")

    assert btc_url.endswith("/chart/?symbol=KRAKEN:BTCUSDT&interval=15")
    assert slp_url.endswith("/chart/?symbol=KRAKEN:SLPUSD&interval=15")
    assert unlisted_url.endswith("/chart/?symbol=COINBASE:UNKNOWNUSDT&interval=15")

def test_format_alert_message_includes_coinsph_execution_status():
    sig = IntradaySignal(
        asset="SOL/USDT",
        action="BUY",
        confidence="HIGH",
        entry_price=200.0,
        stop_loss=197.0,
        take_profit=205.0,
        reasoning="15m bullish EMA crossover above 1h EMA 21.",
    )

    dry_msg = notifier.format_alert_message(
        sig,
        execution_result={"mode": "DRY_RUN", "asset": "SOL/USDT", "qty": 0.125, "usdt": 25.0},
    )
    assert "<b>Coins.ph Auto-Trade (DRY-RUN):</b> Simulated BUY <code>0.125</code> (<code>$25.0</code>)" in dry_msg

    live_msg = notifier.format_alert_message(
        sig,
        execution_result={"mode": "LIVE", "asset": "SOL/USDT", "qty": 0.125, "entry_price": 200.2},
    )
    assert "<b>Coins.ph Auto-Trade (LIVE):</b> Filled BUY <code>0.125</code> @ <code>200.2</code>" in live_msg

def test_telegram_alert_caps_displayed_size_at_max_trade_usdt(mocker):
    mocker.patch.object(settings, "account_balance", 25.0)
    mocker.patch.object(settings, "risk_per_trade_pct", 1.5)
    mocker.patch.object(settings, "auto_trade_enabled", True)
    mocker.patch.object(settings, "max_trade_usdt", 8.0)

    mock_post = mocker.patch("jc_trading_ai.notifier.requests.post")
    sig = IntradaySignal(
        asset="SOL/USDT",
        action="BUY",
        confidence="HIGH",
        entry_price=200.0,
        stop_loss=197.0,
        take_profit=207.0,
        reasoning="Bullish EMA 9/21 cross with 1.8x volume surge.",
    )

    notifier.send_telegram_alert(sig)
    payload_text = mock_post.call_args[1]["json"]["text"]

    assert "Size (1.5% max, capped):" in payload_text
    assert "$8.00" in payload_text