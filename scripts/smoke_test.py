"""End-to-end smoke test against a running local stack."""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx

BASE_URL = "http://localhost:8000"


def build_transaction(
    transaction_id: str,
    user_id: str,
    amount: float,
    country: str,
    lat: float | None = None,
    lon: float | None = None,
    offset_seconds: int = 0,
) -> dict:
    timestamp = (datetime.now(UTC) - timedelta(seconds=offset_seconds)).isoformat()
    return {
        "transaction_id": transaction_id,
        "user_id": user_id,
        "amount": amount,
        "currency": "USD",
        "merchant_name": "Test Merchant",
        "merchant_country": country,
        "latitude": lat,
        "longitude": lon,
        "timestamp": timestamp,
    }


async def main() -> None:
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=10.0) as client:
        health = await client.get("/health")
        print("Health:", health.json())

        print("Sending velocity burst")
        for index in range(6):
            response = await client.post(
                "/transaction",
                json=build_transaction(f"v-{index}", "user_velocity", 50, "US"),
            )
            print(f"  v-{index}: {response.status_code}")

        print("Sending geo-impossible sequence")
        await client.post(
            "/transaction",
            json=build_transaction("g-1", "user_geo", 100, "GB", 51.5, -0.1, offset_seconds=60),
        )
        await client.post(
            "/transaction",
            json=build_transaction("g-2", "user_geo", 100, "US", 40.7, -74.0),
        )

        print("Sending amount outlier sequence")
        for index in range(10):
            await client.post(
                "/transaction",
                json=build_transaction(f"a-base-{index}", "user_amount", 20, "US"),
            )
        spike = await client.post(
            "/transaction",
            json=build_transaction("a-spike", "user_amount", 5000, "US"),
        )
        print(f"  spike: {spike.status_code}")

        await asyncio.sleep(1)

        alerts = (await client.get("/alerts")).json()
        print("Alerts:")
        for alert in alerts:
            print(f"  [{alert['level'].upper()}] {alert['user_id']}: {alert['reason']}")


if __name__ == "__main__":
    asyncio.run(main())
