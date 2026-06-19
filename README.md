# Behavioural Anomaly Detection

Real-time transaction anomaly detection service for digital banking operations. Flags unusual member activity (velocity spikes, geo-impossible transitions, amount outliers) and routes alerts to operations teams.

[![CI](https://github.com/abhiram-120/bitcoin-anamoly-project/actions/workflows/ci.yml/badge.svg)](https://github.com/abhiram-120/bitcoin-anamoly-project/actions/workflows/ci.yml)

## Overview

This repository contains the v1 rule-based detection engine: a containerised FastAPI service with PostgreSQL persistence, Redis-backed state, and asynchronous event processing.

| Component | Status |
|-----------|--------|
| Transaction ingestion API | Implemented |
| Redis Pub/Sub pipeline | Implemented |
| PostgreSQL persistence and threshold storage | Implemented |
| Velocity, geo, and amount detection rules | Implemented |
| Tiered alerts (`warn`, `review`, `block`) | Implemented |
| Docker Compose deployment | Implemented |
| GitHub Actions CI | Implemented |
| ML scoring layer | Planned |
| NLP support-ticket clustering | Planned |

## Architecture

```
POST /transaction
    -> FastAPI (persist to PostgreSQL)
    -> Redis channel: transactions
    -> Background subscriber
        -> velocity rule
        -> geo rule
        -> amount rule
    -> Alert persisted + published to alerts channel
    -> GET /alerts
```

**Runtime stack:** Python 3.12, FastAPI, asyncpg, Redis, PostgreSQL, Docker, GitHub Actions

## Quick start

Requirements: Docker and Docker Compose.

```bash
git clone https://github.com/abhiram-120/bitcoin-anamoly-project.git
cd bitcoin-anamoly-project
cp .env.example .env
docker compose up --build
```

- API: http://localhost:8000
- OpenAPI docs: http://localhost:8000/docs

Local development with hot reload:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```

## Detection rules

Thresholds are stored in PostgreSQL and can be updated at runtime via `PUT /thresholds/{key}` without restarting the service.

### Velocity spike

Counts transactions per user in a rolling Redis sorted-set window.

| Key | Default | Description |
|-----|---------|-------------|
| `velocity_window_seconds` | 300 | Rolling window size (seconds) |
| `velocity_max_warn` | 5 | Warn threshold |
| `velocity_max_block` | 10 | Block threshold |

### Geo-impossible transition

Compares haversine distance against maximum plausible travel speed (default 900 km/h).

| Key | Default | Description |
|-----|---------|-------------|
| `geo_impossible_speed_kmh` | 900 | Maximum plausible speed |

### Amount outlier

Compares the current amount against a rolling per-user average (last 50 transactions).

| Key | Default | Description |
|-----|---------|-------------|
| `amount_warn_multiplier` | 3.0 | Warn multiplier |
| `amount_block_multiplier` | 10.0 | Block multiplier |
| `amount_min_history` | 5 | Minimum history before evaluation |

## Alert levels

| Level | Action |
|-------|--------|
| `warn` | Log and monitor |
| `review` | Queue for manual review |
| `block` | Trigger immediate action |

## API

### Ingest transaction

```http
POST /transaction
Content-Type: application/json

{
  "transaction_id": "txn-001",
  "user_id": "user-abc",
  "amount": 5000.00,
  "currency": "USD",
  "merchant_name": "Acme Corp",
  "merchant_country": "US",
  "latitude": 40.7128,
  "longitude": -74.0060,
  "timestamp": "2024-01-15T14:30:00Z"
}
```

Returns `202 Accepted`. Detection runs asynchronously.

### List alerts

```http
GET /alerts
GET /alerts?user_id=user-abc
GET /alerts?level=block
```

### Update threshold

```http
PUT /thresholds/velocity_max_warn
Content-Type: application/json

{ "value": 3 }
```

### Health check

```http
GET /health
```

## Verification

```bash
pip install httpx
python scripts/smoke_test.py
```

## Project layout

```
app/
  main.py          API routes and lifecycle
  detector.py      Rule-based detection engine
  subscriber.py    Redis consumer
  database.py      PostgreSQL pool and schema
  redis_client.py  Redis client
  schemas.py       Request/response models
  config.py        Environment configuration
scripts/
  smoke_test.py    End-to-end verification script
tests/
  test_detector.py Unit tests for detection rules
```

## Roadmap

Planned extensions (not included in this repository):

- Isolation Forest scoring on engineered transaction features
- Support-ticket embeddings with pgvector and HDBSCAN clustering
- LLM-generated cluster summaries for operations workflows

The ingestion and alerting pipeline is designed so these layers can be added without changing the core event flow.

## Design notes

**Rules before ML:** Rule checks are interpretable, auditable, and do not require labelled production data.

**Redis Pub/Sub:** Suitable for a single-consumer alerting path with low operational overhead. Redis Streams or Kafka are the next step if replay or multi-consumer fan-out is required.

**Database-backed thresholds:** Fraud thresholds change frequently; configuration updates should not require redeployment.

## License

MIT
