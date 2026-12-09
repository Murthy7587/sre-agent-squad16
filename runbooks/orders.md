# Orders incident runbook

Document ID: RB-ORDERS-01. Version: 1. Synthetic development environment.

## Alert

Orders processing delayed.

## Read-only investigation

Check the pending worker backlog in jobs. A backlog above the profile threshold supports a queueing explanation. This signal alone cannot identify why workers fell behind.

- Read `worker_backlog` for the current incident. A value strictly above 80 supports **Orders worker backlog**.

## Decision

Collect one scoped observation per probe. Cite their IDs when exactly one signal breaches. If signals conflict, none breach, an aggregate is missing or duplicated, or the call budget prevents comparison, record the gap and return inconclusive.
