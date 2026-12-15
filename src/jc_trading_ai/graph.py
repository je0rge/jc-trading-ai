import time
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.graph import END, StateGraph
from jc_trading_ai.config import settings
from jc_trading_ai.fetchers import fetch_crypto_setup, get_crypto_scan_universe
from jc_trading_ai.notifier import is_on_cooldown, send_telegram_alert
from jc_trading_ai.portfolio import evaluate_open_positions, sync_telegram_commands, record_heartbeat
from jc_trading_ai.schemas import AgentState, IntradaySignal
from jc_trading_ai.executor import execute_spot_signal

def _deterministic_fallback_signal(item: dict) -> IntradaySignal:
    """Computes a rule-based signal if Gemini hits a rate limit or API error."""
    m15 = item["15m"]
    h1 = item["1h"]
    close = float(m15["close"])
    atr = float(m15["atr_14"])
    reason_tag = m15["trigger_reason"]

    bull_15m = m15["ema_9"] > m15["ema_21"] or m15["rsi_14"] < 32
    bear_15m = m15["ema_9"] < m15["ema_21"] or m15["rsi_14"] > 68
    bull_1h = h1["close"] > h1["ema_21"]
    bear_1h = h1["close"] < h1["ema_21"]

    if bull_15m and bull_1h:
        return IntradaySignal(
            asset=item["asset"],
            action="BUY",
            confidence="MEDIUM",
            entry_price=round(close, 4),
            stop_loss=round(close - 1.5 * atr, 4),
            take_profit=round(close + 3.5 * atr, 4),
            reasoning=f"[Fallback Mode] {reason_tag} ({m15['volume_ratio']}x vol) aligned above 1h EMA 21.",
        )

    if bear_15m and bear_1h:
        return IntradaySignal(
            asset=item["asset"],
            action="SELL",
            confidence="MEDIUM",
            entry_price=round(close, 4),
            stop_loss=round(close + 1.5 * atr, 4),
            take_profit=round(close - 3.5 * atr, 4),
            reasoning=f"[Fallback Mode] {reason_tag} ({m15['volume_ratio']}x vol) aligned below 1h EMA 21.",
        )

    return IntradaySignal(
        asset=item["asset"],
        action="SKIP",
        confidence="LOW",
        entry_price=round(close, 4),
        stop_loss=round(close, 4),
        take_profit=round(close, 4),
        reasoning="[Fallback Mode] 15m trigger conflicts with 1h EMA 21 trend.",
    )

def scan_markets_node(state: AgentState) -> AgentState:
    positions = sync_telegram_commands()
    exit_signals = evaluate_open_positions(positions)

    candidates = []
    crypto_universe = get_crypto_scan_universe()
    print(f"Scanning {len(crypto_universe)} crypto pairs (Open holdings: {len(positions)})...")

    for sym in crypto_universe:
        if sym in positions:
            continue  # Already holding this pair; monitored via evaluate_open_positions
        try:
            setup = fetch_crypto_setup(sym)
            if setup:
                candidates.append(setup)
        except Exception as exc:
            print(f"[Crypto Error] {sym}: {exc}")

    record_heartbeat()
    return {"candidates": candidates, "signals": exit_signals}

def evaluate_setups_node(state: AgentState) -> AgentState:
    if not state["candidates"]:
        return state

    llm = ChatGoogleGenerativeAI(
        model=settings.gemini_model,
        google_api_key=settings.gemini_api_key,
    ).with_structured_output(IntradaySignal)

    signals: list[IntradaySignal] = list(state.get("signals", []))
    for idx, item in enumerate(state["candidates"]):
        if idx > 0:
            time.sleep(1.5)  # Gentle pacing to stay well inside free-tier RPM quotas

        prompt = f"""
        Evaluate this intraday setup (15m entry + 1h trend filter):
        {item}

        Rules:
        - Only issue BUY if 15m momentum is bullish AND 1h price > 1h EMA_21 (or RSI < 30 bounce at support).
        - Only issue SELL if 15m momentum is bearish AND 1h price < 1h EMA_21 (or RSI > 70 rejection).
        - Set stop_loss ~1.5x 15m ATR away from close, and take_profit ~3.5x 15m ATR away.
        - If 15m and 1h conflict, return action='SKIP'.
        """
        try:
            decision = llm.invoke(prompt)
        except Exception as exc:
            print(f"[Gemini Warning] {item['asset']} fallback triggered: {exc}")
            decision = _deterministic_fallback_signal(item)

        if decision.action in ("BUY", "SELL") and decision.confidence != "LOW":
            signals.append(decision)

    return {"candidates": state["candidates"], "signals": signals}

def notify_node(state: AgentState) -> AgentState:
    if not state["signals"]:
        print("No high-probability setups found this cycle.")
        return state

    for sig in state["signals"]:
        if sig.action == "HOLD":
            continue
        if sig.action == "SELL" and not sig.reasoning.startswith("HOLDING "):
            continue
        try:
            if is_on_cooldown(sig.asset):
                print(f"Skipping {sig.asset} (cooldown active).")
                continue
            exec_result = execute_spot_signal(sig)
            send_telegram_alert(sig, bypass_cooldown=False, execution_result=exec_result)
        except Exception as exc:
            print(f"[Notify/Execute Error] {sig.asset}: {exc}")

    return state

def build_graph():
    workflow = StateGraph(AgentState)
    workflow.add_node("scan", scan_markets_node)
    workflow.add_node("evaluate", evaluate_setups_node)
    workflow.add_node("notify", notify_node)

    workflow.set_entry_point("scan")
    workflow.add_edge("scan", "evaluate")
    workflow.add_edge("evaluate", "notify")
    workflow.add_edge("notify", END)
    return workflow.compile()

