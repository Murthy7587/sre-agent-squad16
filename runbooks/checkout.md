# Checkout incident runbook

Document ID: RB-CHECKOUT-01. Version: 1. Synthetic development environment.

## Alert

Checkout requests timing out.

## Read-only investigation

Compare p95 database connection acquisition wait and inventory lookup duration, both in milliseconds. Elevated acquisition wait isolates database pool contention when inventory latency is normal. The reverse pattern supports a slow inventory dependency.

- Read `db_pool_wait_p95_ms` for the current incident. A value strictly above 200 supports **Database connection pool contention**.
- Read `inventory_p95_ms` for the current incident. A value strictly above 800 supports **Slow inventory lookup**.

## Decision

Collect one scoped observation per probe. Cite their IDs when exactly one signal breaches. If signals conflict, none breach, an aggregate is missing or duplicated, or the call budget prevents comparison, record the gap and return inconclusive.
