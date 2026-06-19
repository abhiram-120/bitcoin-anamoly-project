"""Unit tests for the rule-based detector."""

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.detector import RuleBasedDetector, haversine_km
from app.schemas import AlertLevel, Transaction


def make_txn(**kwargs) -> Transaction:
    defaults = {
        "transaction_id": "txn-001",
        "user_id": "user-test",
        "amount": 50.0,
        "currency": "USD",
        "merchant_name": "Test",
        "merchant_country": "US",
        "latitude": 40.7,
        "longitude": -74.0,
        "timestamp": datetime.now(UTC),
    }
    defaults.update(kwargs)
    return Transaction(**defaults)


def make_detector(redis_mock, db_mock) -> RuleBasedDetector:
    detector = RuleBasedDetector(redis_mock, db_mock)
    detector._thresholds = {
        "velocity_window_seconds": 300,
        "velocity_max_warn": 5,
        "velocity_max_block": 10,
        "amount_warn_multiplier": 3.0,
        "amount_block_multiplier": 10.0,
        "amount_min_history": 5,
        "geo_impossible_speed_kmh": 900.0,
    }
    return detector


def test_haversine_london_nyc():
    distance = haversine_km(51.5, -0.1, 40.7, -74.0)
    assert 5500 < distance < 5600


def test_haversine_same_point():
    assert haversine_km(10.0, 10.0, 10.0, 10.0) == 0.0


@pytest.mark.asyncio
async def test_velocity_warn():
    redis = AsyncMock()
    db = AsyncMock()
    detector = make_detector(redis, db)

    pipe_mock = AsyncMock()
    pipe_mock.execute = AsyncMock(return_value=[None, None, 7, None])
    redis.pipeline = MagicMock(return_value=pipe_mock)

    result = await detector._velocity(make_txn())
    assert result is not None
    assert result[0] == AlertLevel.warn


@pytest.mark.asyncio
async def test_velocity_review():
    redis = AsyncMock()
    db = AsyncMock()
    detector = make_detector(redis, db)

    pipe_mock = AsyncMock()
    pipe_mock.execute = AsyncMock(return_value=[None, None, 8, None])
    redis.pipeline = MagicMock(return_value=pipe_mock)

    result = await detector._velocity(make_txn())
    assert result is not None
    assert result[0] == AlertLevel.review


@pytest.mark.asyncio
async def test_velocity_block():
    redis = AsyncMock()
    db = AsyncMock()
    detector = make_detector(redis, db)

    pipe_mock = AsyncMock()
    pipe_mock.execute = AsyncMock(return_value=[None, None, 15, None])
    redis.pipeline = MagicMock(return_value=pipe_mock)

    result = await detector._velocity(make_txn())
    assert result is not None
    assert result[0] == AlertLevel.block


@pytest.mark.asyncio
async def test_velocity_clean():
    redis = AsyncMock()
    db = AsyncMock()
    detector = make_detector(redis, db)

    pipe_mock = AsyncMock()
    pipe_mock.execute = AsyncMock(return_value=[None, None, 3, None])
    redis.pipeline = MagicMock(return_value=pipe_mock)

    result = await detector._velocity(make_txn())
    assert result is None


@pytest.mark.asyncio
async def test_geo_impossible_block():
    redis = AsyncMock()
    db = AsyncMock()
    detector = make_detector(redis, db)

    one_min_ago = (datetime.now(UTC) - timedelta(minutes=1)).timestamp()
    redis.get = AsyncMock(
        return_value=json.dumps(
            {"lat": 51.5, "lon": -0.1, "ts": one_min_ago, "country": "GB"}
        )
    )
    redis.setex = AsyncMock()

    txn = make_txn(latitude=40.7, longitude=-74.0, merchant_country="US")
    result = await detector._geo(txn)

    assert result is not None
    assert result[0] == AlertLevel.block
    assert "GB" in result[1]
    assert "US" in result[1]


@pytest.mark.asyncio
async def test_geo_no_previous_location():
    redis = AsyncMock()
    db = AsyncMock()
    detector = make_detector(redis, db)

    redis.get = AsyncMock(return_value=None)
    redis.setex = AsyncMock()

    result = await detector._geo(make_txn(latitude=40.7, longitude=-74.0))
    assert result is None


@pytest.mark.asyncio
async def test_geo_skipped_without_coordinates():
    redis = AsyncMock()
    db = AsyncMock()
    detector = make_detector(redis, db)

    result = await detector._geo(make_txn(latitude=None, longitude=None))
    assert result is None


@pytest.mark.asyncio
async def test_amount_outlier_warn():
    redis = AsyncMock()
    db = AsyncMock()
    detector = make_detector(redis, db)

    redis.lpush = AsyncMock()
    redis.ltrim = AsyncMock()
    redis.expire = AsyncMock()
    redis.lrange = AsyncMock(
        return_value=["100", "20", "20", "20", "20", "20", "20", "20", "20", "20", "20"]
    )

    result = await detector._amount(make_txn(amount=100.0))
    assert result is not None
    assert result[0] == AlertLevel.warn


@pytest.mark.asyncio
async def test_amount_outlier_block():
    redis = AsyncMock()
    db = AsyncMock()
    detector = make_detector(redis, db)

    redis.lpush = AsyncMock()
    redis.ltrim = AsyncMock()
    redis.expire = AsyncMock()
    redis.lrange = AsyncMock(return_value=["5000"] + ["20"] * 10)

    result = await detector._amount(make_txn(amount=5000.0))
    assert result is not None
    assert result[0] == AlertLevel.block


@pytest.mark.asyncio
async def test_amount_insufficient_history():
    redis = AsyncMock()
    db = AsyncMock()
    detector = make_detector(redis, db)

    redis.lpush = AsyncMock()
    redis.ltrim = AsyncMock()
    redis.expire = AsyncMock()
    redis.lrange = AsyncMock(return_value=["5000", "20"])

    result = await detector._amount(make_txn(amount=5000.0))
    assert result is None
