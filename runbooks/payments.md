# Payments incident runbook

Document ID: RB-PAYMENTS-01. Version: 1. Synthetic development environment.

## Alert

HTTP 504.

## Read-only investigation

Compare gateway queue depth (queued requests) with upstream processor p95 latency (ms). A large queue with normal processor latency supports gateway saturation. High processor latency with a normal queue supports a slow processor.

- Read `gateway_queue_depth` for the current incident. A value strictly above 100 supports **Gateway queue saturation**.
- Read `processor_p95_ms` for the current incident. A value strictly above 750 supports **Upstream processor latency**.

## Decision

Collect one scoped observation per probe. Cite their IDs when exactly one signal breaches. If signals conflict, none breach, an aggregate is missing or duplicated, or the call budget prevents comparison, record the gap and return inconclusive.
