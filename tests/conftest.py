import os
from unittest.mock import patch
import pytest

# Ensure Settings() initializes cleanly during test collection without a .env file
os.environ.setdefault("GEMINI_API_KEY", "test-gemini-key")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-bot-token")
os.environ.setdefault("TELEGRAM_CHAT_ID", "123456789")

@pytest.fixture(autouse=True)
def reset_cooldown_state():
    """Clear in-memory cooldown timestamps before and after every test."""
    from jc_trading_ai import notifier

    notifier._last_alerted.clear()
    notifier._get_kraken_pairs.cache_clear()
    with patch(
        "jc_trading_ai.notifier._get_kraken_pairs",
        return_value=frozenset({"BTC/USDT", "ETH/USDT", "SOL/USDT"}),
    ):
        yield
    notifier._last_alerted.clear()
    notifier._get_kraken_pairs.cache_clear()

@pytest.fixture(autouse=True)
def mock_crypto_universe():
    """Prevent live exchange ticker calls during graph tests."""
    with patch(
        "jc_trading_ai.graph.get_crypto_scan_universe",
        return_value=["BTC/USDT", "ETH/USDT", "SOL/USDT"],
    ):
        yield

@pytest.fixture(autouse=True)
def mock_portfolio_sync():
    """Prevent live Telegram getUpdates calls during graph tests."""
    with patch("jc_trading_ai.graph.sync_telegram_commands", return_value={}):
        yield

@pytest.fixture(autouse=True)
def mock_usdt_php_rate():
    """Provide a deterministic USDT->PHP rate during unit tests."""
    with patch("jc_trading_ai.fetchers.get_usdt_php_rate", return_value=58.0):
        yield