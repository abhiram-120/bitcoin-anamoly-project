import json
import logging
import math
from typing import Optional

from app.schemas import AlertLevel, Transaction

logger = logging.getLogger(__name__)

EARTH_RADIUS_KM = 6371


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return great-circle distance between two coordinates in kilometres."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


class RuleBasedDetector:
    def __init__(self, redis, db_pool):
        self.redis = redis
        self.db = db_pool
        self._thresholds: dict[str, float] = {}

    async def _load_thresholds(self) -> None:
        async with self.db.acquire() as conn:
            rows = await conn.fetch("SELECT key, value FROM risk_thresholds")
            self._thresholds = {row["key"]: row["value"] for row in rows}

    def _threshold(self, key: str, default: float) -> float:
        return self._thresholds.get(key, default)

    async def detect(self, txn: Transaction) -> Optional[tuple[AlertLevel, str]]:
        await self._load_thresholds()

        for check in (self._velocity, self._geo, self._amount):
            result = await check(txn)
            if result:
                return result
        return None

    async def _velocity(self, txn: Transaction) -> Optional[tuple[AlertLevel, str]]:
        window = int(self._threshold("velocity_window_seconds", 300))
        warn_limit = int(self._threshold("velocity_max_warn", 5))
        block_limit = int(self._threshold("velocity_max_block", 10))
        review_limit = warn_limit + max(1, (block_limit - warn_limit) // 2)

        key = f"vel:{txn.user_id}"
        now_ts = txn.timestamp.timestamp()
        window_start = now_ts - window

        pipe = self.redis.pipeline()
        pipe.zadd(key, {txn.transaction_id: now_ts})
        pipe.zremrangebyscore(key, 0, window_start)
        pipe.zcard(key)
        pipe.expire(key, window * 2)
        results = await pipe.execute()
        count = results[2]
        window_minutes = window // 60

        if count > block_limit:
            return (
                AlertLevel.block,
                f"Velocity spike: {count} txns in {window_minutes}min (limit {block_limit})",
            )
        if count > review_limit:
            return (
                AlertLevel.review,
                f"High velocity: {count} txns in {window_minutes}min (review threshold {review_limit})",
            )
        if count > warn_limit:
            return (
                AlertLevel.warn,
                f"Elevated velocity: {count} txns in {window_minutes}min (limit {warn_limit})",
            )
        return None

    async def _geo(self, txn: Transaction) -> Optional[tuple[AlertLevel, str]]:
        if txn.latitude is None or txn.longitude is None:
            return None

        max_speed = self._threshold("geo_impossible_speed_kmh", 900.0)
        key = f"loc:{txn.user_id}"
        last_raw = await self.redis.get(key)

        await self.redis.setex(
            key,
            86400,
            json.dumps(
                {
                    "lat": txn.latitude,
                    "lon": txn.longitude,
                    "ts": txn.timestamp.timestamp(),
                    "country": txn.merchant_country,
                }
            ),
        )

        if not last_raw:
            return None

        last = json.loads(last_raw)
        hours_elapsed = (txn.timestamp.timestamp() - last["ts"]) / 3600
        if hours_elapsed < 0.001:
            return None

        distance_km = haversine_km(
            last["lat"], last["lon"], txn.latitude, txn.longitude
        )
        required_hours = distance_km / max_speed

        if distance_km > 100 and hours_elapsed < required_hours:
            implied_speed = distance_km / hours_elapsed
            severity = (
                AlertLevel.block if implied_speed > max_speed * 2 else AlertLevel.review
            )
            return (
                severity,
                f"Geo-impossible: {distance_km:.0f}km in {hours_elapsed * 60:.1f}min "
                f"({last['country']} to {txn.merchant_country}, implied {implied_speed:.0f}km/h)",
            )
        return None

    async def _amount(self, txn: Transaction) -> Optional[tuple[AlertLevel, str]]:
        warn_mult = self._threshold("amount_warn_multiplier", 3.0)
        block_mult = self._threshold("amount_block_multiplier", 10.0)
        min_history = int(self._threshold("amount_min_history", 5))
        review_mult = warn_mult + (block_mult - warn_mult) / 2

        key = f"amt:{txn.user_id}"
        await self.redis.lpush(key, txn.amount)
        await self.redis.ltrim(key, 0, 49)
        await self.redis.expire(key, 86400 * 7)

        raw = await self.redis.lrange(key, 0, -1)
        amounts = [float(value) for value in raw]
        if len(amounts) < min_history:
            return None

        history = amounts[1:] if len(amounts) > 1 else amounts
        average = sum(history) / len(history)
        if average == 0:
            return None

        ratio = txn.amount / average
        if ratio > block_mult:
            return (
                AlertLevel.block,
                f"Amount outlier: ${txn.amount:.2f} is {ratio:.1f}x user avg ${average:.2f}",
            )
        if ratio > review_mult:
            return (
                AlertLevel.review,
                f"Suspicious amount: ${txn.amount:.2f} is {ratio:.1f}x user avg ${average:.2f}",
            )
        if ratio > warn_mult:
            return (
                AlertLevel.warn,
                f"Elevated amount: ${txn.amount:.2f} is {ratio:.1f}x user avg ${average:.2f}",
            )
        return None
