import json
import logging

from app.detector import RuleBasedDetector
from app.schemas import Transaction

logger = logging.getLogger(__name__)


async def start_subscriber(redis, db_pool) -> None:
    """Consume transaction events, run detection, and persist alerts."""
    detector = RuleBasedDetector(redis, db_pool)
    pubsub = redis.pubsub()
    await pubsub.subscribe("transactions")
    logger.info("Subscriber listening on channel transactions")

    async for message in pubsub.listen():
        if message["type"] != "message":
            continue

        try:
            txn = Transaction(**json.loads(message["data"]))
            result = await detector.detect(txn)
            if not result:
                continue

            level, reason = result
            async with db_pool.acquire() as conn:
                await conn.execute(
                    """
                    INSERT INTO alerts (transaction_id, user_id, level, reason)
                    VALUES ($1, $2, $3, $4)
                    """,
                    txn.transaction_id,
                    txn.user_id,
                    level.value,
                    reason,
                )

            await redis.publish(
                "alerts",
                json.dumps(
                    {
                        "transaction_id": txn.transaction_id,
                        "user_id": txn.user_id,
                        "level": level.value,
                        "reason": reason,
                    }
                ),
            )
            logger.warning("alert level=%s user=%s reason=%s", level.value, txn.user_id, reason)

        except Exception:
            logger.exception("Failed to process transaction event: %s", message.get("data"))
