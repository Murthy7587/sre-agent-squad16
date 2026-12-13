# Runbook 05: Duplicate charges

**Sample ICM:** Customers report being charged twice since 19:40.
**Severity:** SEV1.

## Diagnose
1. Find successful debits sharing an order ID or idempotency key.
2. Check Redis for failover, restart or evictions around the start time.
3. Check logs for client or service retries on the same order.
4. Check recent changes to idempotency or retry logic.

## Fix (needs approval)
- Pause automatic retries.
- If idempotency cannot be guaranteed, hold new payment attempts for orders already in progress.
- Restore the idempotency check, backed by a unique constraint in the database.

## Do not
- Refund automatically. Produce a refund candidate list for the Payments team.

## Verify and close
- No new duplicates for 30 minutes.
- Every candidate reconciled against the provider statement before refund.
