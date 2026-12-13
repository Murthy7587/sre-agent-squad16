# Runbook 04: Database connection pool exhaustion

**Sample ICM:** Checkout p95 latency at 6 s and timeouts since 16:05.
**Severity:** SEV1 if payments are failing, SEV2 if only slow.

## Diagnose
1. Confirm pool usage is near 100% and requests are waiting for connections.
2. Find long-running queries:
       SELECT pid, now() - query_start AS duration, application_name, query
       FROM pg_stat_activity WHERE state = 'active' ORDER BY duration DESC;
3. Check blocking locks with pg_blocking_pids(pid).
4. Identify the owner of the query (report job, new release, manual session).

## Fix (needs approval)
- Cancel a safe read-only query: SELECT pg_cancel_backend(<pid>);
- Pause the job that started it.
- If a release introduced the query, continue with runbook 01.

## Do not
- Cancel a payment or ledger write transaction without database on-call review.
- Raise the pool size without checking the database connection limit.

## Verify and close
- Pool usage and p95 latency back to baseline for 10 minutes.
- Follow up: statement timeout, index, move reports to a read replica.
