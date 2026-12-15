from unittest.mock import MagicMock
from jc_trading_ai.graph import build_graph
from jc_trading_ai.schemas import IntradaySignal


def _mock_candidate(asset: str = "BTC/USDT", asset_type: str = "CRYPTO") -> dict:
    return {
        "asset": asset,
        "type": asset_type,
        "15m": {
            "close": 65000.0,
            "ema_9": 65100.0,
            "ema_21": 64900.0,
            "rsi_14": 58.5,
            "atr_14": 300.0,
            "triggered": True,
            "trigger_reason": "Bullish EMA 9/21 cross",
        },
        "1h": {
            "close": 65000.0,
            "ema_9": 64800.0,
            "ema_21": 64200.0,
            "rsi_14": 61.0,
            "atr_14": 750.0,
            "triggered": False,
            "trigger_reason": "None",
        },
    }


def _mock_llm_chain(mocker, return_signal: IntradaySignal):
    """Patches ChatOpenAI so .with_structured_output().invoke() returns a deterministic signal."""
    mock_structured_llm = MagicMock()
    mock_structured_llm.invoke.return_value = return_signal

    mock_chat_cls = mocker.patch("jc_trading_ai.graph.ChatGoogleGenerativeAI")
    mock_chat_cls.return_value.with_structured_output.return_value = mock_structured_llm
    return mock_structured_llm


def test_full_pipeline_sends_alert_for_valid_high_confidence_signal(mocker):
    # 1. Mock market scan: only BTC/USDT triggers; other symbols return None
    mocker.patch(
        "jc_trading_ai.graph.fetch_crypto_setup",
        side_effect=lambda sym: _mock_candidate("BTC/USDT") if sym == "BTC/USDT" else None,
    )

    # 2. Mock LLM returning an actionable HIGH confidence BUY signal
    expected_signal = IntradaySignal(
        asset="BTC/USDT",
        action="BUY",
        confidence="HIGH",
        entry_price=65000.0,
        stop_loss=64550.0,
        take_profit=65750.0,
        reasoning="15m bullish EMA crossover aligns cleanly with 1h uptrend above EMA 21.",
    )
    mock_llm = _mock_llm_chain(mocker, expected_signal)

    # 3. Mock Telegram HTTP POST
    mock_post = mocker.patch("jc_trading_ai.notifier.requests.post")

    # 4. Run compiled LangGraph pipeline
    app = build_graph()
    final_state = app.invoke({"candidates": [], "signals": []})

    assert len(final_state["candidates"]) == 1
    assert len(final_state["signals"]) == 1
    assert final_state["signals"][0].asset == "BTC/USDT"
    assert final_state["signals"][0].action == "BUY"
    assert mock_llm.invoke.call_count == 1
    assert mock_post.call_count == 1


def test_pipeline_filters_out_low_confidence_or_skip_decisions(mocker):
    mocker.patch(
        "jc_trading_ai.graph.fetch_crypto_setup",
        side_effect=lambda sym: _mock_candidate(sym, "CRYPTO") if sym == "ETH/USDT" else None,
    )

    low_conf_signal = IntradaySignal(
        asset="ETH/USDT",
        action="BUY",
        confidence="LOW",
        entry_price=3200.0,
        stop_loss=3150.0,
        take_profit=3300.0,
        reasoning="Weak momentum with mixed higher-timeframe structure.",
    )
    _mock_llm_chain(mocker, low_conf_signal)
    mock_post = mocker.patch("jc_trading_ai.notifier.requests.post")

    app = build_graph()
    final_state = app.invoke({"candidates": [], "signals": []})

    assert len(final_state["candidates"]) == 1
    assert final_state["signals"] == []
    assert mock_post.call_count == 0


def test_pipeline_skips_llm_and_telegram_when_no_candidates_trigger(mocker):
    mocker.patch("jc_trading_ai.graph.fetch_crypto_setup", return_value=None)

    mock_chat_cls = mocker.patch("jc_trading_ai.graph.ChatGoogleGenerativeAI")
    mock_post = mocker.patch("jc_trading_ai.notifier.requests.post")

    app = build_graph()
    final_state = app.invoke({"candidates": [], "signals": []})

    assert final_state["candidates"] == []
    assert final_state["signals"] == []
    assert mock_chat_cls.call_count == 0
    assert mock_post.call_count == 0


def test_pipeline_resilience_when_single_fetcher_raises_error(mocker):
    def crypto_side_effect(sym: str):
        if sym == "BTC/USDT":
            raise RuntimeError("Exchange rate limit exceeded")
        if sym == "ETH/USDT":
            return _mock_candidate("ETH/USDT", "CRYPTO")
        return None

    mocker.patch("jc_trading_ai.graph.fetch_crypto_setup", side_effect=crypto_side_effect)

    eth_signal = IntradaySignal(
        asset="ETH/USDT",
        action="SELL",
        confidence="MEDIUM",
        entry_price=3400.0,
        stop_loss=3445.0,
        take_profit=3325.0,
        reasoning="15m bearish crossover confirmed below 1h EMA 21.",
    )
    _mock_llm_chain(mocker, eth_signal)
    mock_post = mocker.patch("jc_trading_ai.notifier.requests.post")

    app = build_graph()
    final_state = app.invoke({"candidates": [], "signals": []})

    assert len(final_state["candidates"]) == 1
    assert final_state["candidates"][0]["asset"] == "ETH/USDT"
    assert len(final_state["signals"]) == 1
    assert mock_post.call_count == 1

def test_pipeline_falls_back_to_deterministic_alert_when_gemini_rate_limits(mocker):
    candidate = _mock_candidate("BTC/USDT", "CRYPTO")
    candidate["15m"]["volume_ratio"] = 1.45

    mocker.patch(
        "jc_trading_ai.graph.fetch_crypto_setup",
        side_effect=lambda sym: candidate if sym == "BTC/USDT" else None,
    )

    # Simulate Gemini 429 ResourceExhausted error
    mock_structured_llm = MagicMock()
    mock_structured_llm.invoke.side_effect = RuntimeError("429 ResourceExhausted: Quota exceeded")
    mock_chat_cls = mocker.patch("jc_trading_ai.graph.ChatGoogleGenerativeAI")
    mock_chat_cls.return_value.with_structured_output.return_value = mock_structured_llm

    mock_post = mocker.patch("jc_trading_ai.notifier.requests.post")

    app = build_graph()
    final_state = app.invoke({"candidates": [], "signals": []})

    assert len(final_state["signals"]) == 1
    sig = final_state["signals"][0]
    assert sig.action == "BUY"
    assert "[Fallback Mode]" in sig.reasoning
    assert sig.stop_loss == round(65000.0 - 1.5 * 300.0, 4)
    assert sig.take_profit == round(65000.0 + 3.5 * 300.0, 4)
    assert mock_post.call_count == 1

def test_pipeline_fallback_skips_when_15m_and_1h_trends_conflict(mocker):
    # 15m is bullish (EMA 9 > EMA 21) while 1h is bearish (close < 1h EMA 21)
    conflicting = _mock_candidate("SOL/USDT", "CRYPTO")
    conflicting["15m"]["volume_ratio"] = 1.3
    conflicting["1h"]["close"] = 140.0
    conflicting["1h"]["ema_21"] = 148.0

    mocker.patch(
        "jc_trading_ai.graph.fetch_crypto_setup",
        side_effect=lambda sym: conflicting if sym == "SOL/USDT" else None,
    )

    mock_structured_llm = MagicMock()
    mock_structured_llm.invoke.side_effect = RuntimeError("429 Too Many Requests")
    mock_chat_cls = mocker.patch("jc_trading_ai.graph.ChatGoogleGenerativeAI")
    mock_chat_cls.return_value.with_structured_output.return_value = mock_structured_llm

    mock_post = mocker.patch("jc_trading_ai.notifier.requests.post")

    app = build_graph()
    final_state = app.invoke({"candidates": [], "signals": []})

    assert final_state["signals"] == []
    assert mock_post.call_count == 0

def test_pipeline_skips_fresh_non_holding_sell_alerts_for_spot_only(mocker):
    candidate = _mock_candidate("LINK/USDT", "CRYPTO")
    mocker.patch(
        "jc_trading_ai.graph.fetch_crypto_setup",
        side_effect=lambda sym: candidate if sym == "LINK/USDT" else None,
    )

    mock_structured_llm = MagicMock()
    mock_structured_llm.invoke.return_value = IntradaySignal(
        asset="LINK/USDT",
        action="SELL",
        confidence="HIGH",
        entry_price=6.75,
        stop_loss=6.79,
        take_profit=6.66,
        reasoning="Bearish 15m momentum below 1h EMA 21.",
    )
    mock_chat_cls = mocker.patch("jc_trading_ai.graph.ChatGoogleGenerativeAI")
    mock_chat_cls.return_value.with_structured_output.return_value = mock_structured_llm

    mock_post = mocker.patch("jc_trading_ai.notifier.requests.post")

    app = build_graph()
    app.invoke({"candidates": [], "signals": []})

    assert mock_post.call_count == 0