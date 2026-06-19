from pydantic import BaseModel
from datetime import datetime
from typing import Optional
from enum import Enum


class AlertLevel(str, Enum):
    warn = "warn"
    review = "review"
    block = "block"


class Transaction(BaseModel):
    transaction_id: str
    user_id: str
    amount: float
    currency: str
    merchant_name: str
    merchant_country: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    timestamp: datetime


class ThresholdUpdate(BaseModel):
    value: float
