import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, HTTPException, Query

from app.database import get_pool, init_db
from app.redis_client import get_redis
from app.schemas import Transaction, ThresholdUpdate
from app.subscriber import start_subscriber

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    redis = await get_redis()
    db = await get_pool()
    task = asyncio.create_task(start_subscriber(redis, db))
    logger.info("Application started")
    yield
    task.cancel()


app = FastAPI(
    title="Behavioural Anomaly Detection API",
    version="0.1.0",
    lifespan=lifespan,
)


@app.post("/transaction", status_code=202)
async def ingest_transaction(txn: Transaction) -> dict[str, str]:
    """Accept a transaction and enqueue it for asynchronous detection."""
    db = await get_pool()
    redis = await get_redis()

    async with db.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO transactions
                (transaction_id, user_id, amount, currency,
                 merchant_name, merchant_country, latitude, longitude, timestamp)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            ON CONFLICT (transaction_id) DO NOTHING
            """,
            txn.transaction_id,
            txn.user_id,
            txn.amount,
            txn.currency,
            txn.merchant_name,
            txn.merchant_country,
            txn.latitude,
            txn.longitude,
            txn.timestamp,
        )

    await redis.publish("transactions", txn.model_dump_json())
    return {"status": "accepted", "transaction_id": txn.transaction_id}


@app.get("/alerts")
async def list_alerts(
    user_id: str | None = Query(None),
    level: str | None = Query(None, pattern="^(warn|review|block)$"),
    limit: int = Query(50, ge=1, le=500),
) -> list[dict[str, Any]]:
    """Return recent alerts, optionally filtered by user or severity level."""
    db = await get_pool()
    async with db.acquire() as conn:
        query = "SELECT * FROM alerts WHERE 1=1"
        params: list[Any] = []

        if user_id:
            params.append(user_id)
            query += f" AND user_id = ${len(params)}"
        if level:
            params.append(level)
            query += f" AND level = ${len(params)}"

        params.append(limit)
        query += f" ORDER BY created_at DESC LIMIT ${len(params)}"

        rows = await conn.fetch(query, *params)
        return [dict(row) for row in rows]


@app.get("/thresholds")
async def get_thresholds() -> list[dict[str, Any]]:
    """Return all configured risk thresholds."""
    db = await get_pool()
    async with db.acquire() as conn:
        rows = await conn.fetch(
            "SELECT key, value, updated_at FROM risk_thresholds ORDER BY key"
        )
        return [dict(row) for row in rows]


@app.put("/thresholds/{key}")
async def update_threshold(key: str, body: ThresholdUpdate) -> dict[str, Any]:
    """Update a risk threshold. Changes apply on the next detection cycle."""
    db = await get_pool()
    async with db.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO risk_thresholds (key, value, updated_at)
            VALUES ($1, $2, NOW())
            ON CONFLICT (key) DO UPDATE
                SET value = EXCLUDED.value, updated_at = NOW()
            RETURNING key, value, updated_at
            """,
            key,
            body.value,
        )
    if row is None:
        raise HTTPException(status_code=500, detail="Failed to update threshold")
    return dict(row)


@app.get("/health")
async def health() -> dict[str, Any]:
    """Liveness and dependency check."""
    checks: dict[str, str] = {"database": "down", "redis": "down"}

    try:
        db = await get_pool()
        async with db.acquire() as conn:
            await conn.fetchval("SELECT 1")
        checks["database"] = "up"
    except Exception:
        logger.exception("Database health check failed")

    try:
        redis = await get_redis()
        await redis.ping()
        checks["redis"] = "up"
    except Exception:
        logger.exception("Redis health check failed")

    healthy = all(status == "up" for status in checks.values())
    return {
        "status": "ok" if healthy else "degraded",
        "timestamp": datetime.now(UTC).isoformat(),
        "checks": checks,
    }
