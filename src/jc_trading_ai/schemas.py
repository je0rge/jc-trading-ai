from typing import List, Literal, TypedDict
from pydantic import BaseModel, Field


class IntradaySignal(BaseModel):
    asset: str
    action: Literal["BUY", "SELL", "SKIP"]
    confidence: Literal["HIGH", "MEDIUM", "LOW"]
    entry_price: float
    stop_loss: float
    take_profit: float
    reasoning: str = Field(description="Brief 2-sentence intraday setup breakdown")


class AgentState(TypedDict):
    candidates: List[dict]
    signals: List[IntradaySignal]
