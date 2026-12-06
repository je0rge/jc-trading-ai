from typing import List, Optional
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_ALERT_TEMPLATE = (
    "{emoji} *{action} ALERT: {asset}* ({confidence})\n"
    "• *Entry:* `{entry_price}`\n"
    "• *Stop Loss:* `{stop_loss}`\n"
    "• *Take Profit:* `{take_profit}`\n"
    "• *R:R Ratio:* `1:{rr_ratio}`\n"
    "{position_size}"
    "• *Setup:* {reasoning}\n"
    "📈 [Open 15m TradingView Chart]({chart_url})"
)

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    gemini_api_key: str
    gemini_model: str = "gemini-2.5-flash"
    telegram_bot_token: str
    telegram_chat_id: str

    upstash_redis_rest_url: Optional[str] = None
    upstash_redis_rest_token: Optional[str] = None

    crypto_watchlist: str = "BTC/USDT,ETH/USDT,SLP/USDT"
    top_crypto_volume_limit: int = 15
    alert_cooldown_minutes: int = 60
    min_volume_ratio: float = 1.2

    account_balance: Optional[float] = None
    risk_per_trade_pct: float = 1.0

    tradingview_crypto_exchange: str = "KRAKEN"
    alert_template: str = DEFAULT_ALERT_TEMPLATE

    @field_validator("account_balance", "upstash_redis_rest_url", "upstash_redis_rest_token", mode="before")
    @classmethod
    def _empty_str_to_none(cls, v):
        if v == "":
            return None
        return v

    @field_validator("risk_per_trade_pct", mode="before")
    @classmethod
    def _empty_risk_to_default(cls, v):
        if v == "" or v is None:
            return 1.0
        return v

    @property
    def crypto_symbols(self) -> List[str]:
        return [s.strip() for s in self.crypto_watchlist.split(",") if s.strip()]

settings = Settings()
