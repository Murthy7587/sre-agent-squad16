# Runbook 03: Single bank outage

**Sample ICM:** UPI failures at 6% since 11:20. Cause unknown.
**Severity:** SEV1 if overall failure rate is 5% or higher, otherwise SEV2.

## Diagnose
1. Group failure rate and bank connector latency by bank.
2. Confirm that other banks are normal.
3. Look for timeout errors (for example BANK_TIMEOUT) for the affected bank.
4. Check deploys. If a release happened, compare versions: equal failures on both point away from the deploy.

## Fix (needs approval)
- Open the circuit breaker for that bank, or reroute to a backup provider if one supports it.
- Show customers a "bank temporarily unavailable" message.
- Draft an escalation to the bank with times, error rates and sample transaction IDs.

## Do not
- Roll back a release without version evidence.
- Retry a payment with unknown status. Query the provider for its status first.

## Verify and close
- Overall failure rate back below 1%.
- Send test traffic gradually before closing the circuit breaker.
- Hand pending transactions to the Payments team for reconciliation.
