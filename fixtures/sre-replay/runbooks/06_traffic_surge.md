# Runbook 06: Festive traffic surge

**Sample ICM:** Latency and 503 errors rising since the sale opened at 00:00.
**Severity:** SEV1 if payments are failing.

## Diagnose
1. Compare request rate with the normal level for the same hour.
2. Check pod CPU, memory, restarts and autoscaler limits.
3. Check headroom in the database, Kafka, Redis and bank rate limits.
4. Rule out retry storms or abusive traffic.

## Fix (needs approval)
- Scale the saturated service, within what the database and banks can take.
- Rate-limit or turn off non-critical APIs (offers, history, recommendations).
- Queue or reject excess requests early with a clear message.

## Do not
- Scale past downstream limits.
- Rate-limit payment status checks or callbacks.

## Verify and close
- Success rate and latency at baseline.
- Scale down gradually after traffic falls.
- Follow up: load test and pre-scale before the next sale.
