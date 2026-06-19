import asyncpg

from app.config import settings

_pool: asyncpg.Pool | None = None


async def get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(
            settings.database_url,
            min_size=2,
            max_size=10,
            command_timeout=30,
        )
    return _pool


async def init_db() -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS transactions (
                transaction_id   TEXT PRIMARY KEY,
                user_id          TEXT NOT NULL,
                amount           DOUBLE PRECISION NOT NULL,
                currency         TEXT NOT NULL,
                merchant_name    TEXT,
                merchant_country TEXT,
                latitude         DOUBLE PRECISION,
                longitude        DOUBLE PRECISION,
                timestamp        TIMESTAMPTZ NOT NULL,
                created_at       TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS alerts (
                id             SERIAL PRIMARY KEY,
                transaction_id TEXT NOT NULL,
                user_id        TEXT NOT NULL,
                level          TEXT NOT NULL CHECK (level IN ('warn', 'review', 'block')),
                reason         TEXT NOT NULL,
                created_at     TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE INDEX IF NOT EXISTS idx_alerts_user ON alerts(user_id);
            CREATE INDEX IF NOT EXISTS idx_alerts_level ON alerts(level);
            CREATE INDEX IF NOT EXISTS idx_alerts_created_at ON alerts(created_at DESC);

            CREATE TABLE IF NOT EXISTS risk_thresholds (
                key        TEXT PRIMARY KEY,
                value      DOUBLE PRECISION NOT NULL,
                updated_at TIMESTAMPTZ DEFAULT NOW()
            );
        """)

        await conn.execute("""
            INSERT INTO risk_thresholds (key, value) VALUES
                ('velocity_window_seconds',   300),
                ('velocity_max_warn',           5),
                ('velocity_max_block',         10),
                ('amount_warn_multiplier',     3.0),
                ('amount_block_multiplier',   10.0),
                ('amount_min_history',          5),
                ('geo_impossible_speed_kmh',  900.0)
            ON CONFLICT (key) DO NOTHING;
        """)
