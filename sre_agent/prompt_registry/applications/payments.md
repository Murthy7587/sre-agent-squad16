# Payments application prompt

Version: 2.0.0

## Diagnostic scope

Use this prompt for payment authorization timeouts or HTTP 504 incidents.
The legacy numeric probes are:

- `gateway_queue_depth`: breach is strictly greater than its profile threshold.
- `processor_p95_ms`: breach is strictly greater than its profile threshold.

Do not infer a threshold or unit that is not supplied in the incident context.
In evidence-diagnosis mode, also correlate logs, spans and configuration events
through payments-api, payment-gateway, processor-adapter and payment-processor.

## Interpretation

- Gateway queue saturation means authorization requests are piling up before dispatch.
- Upstream processor latency means requests leave the gateway but await a processor
  response.
- A timeout alone cannot distinguish gateway pressure from processor delay.

## Evidence-based interpretation

Upstream timeouts can trigger retries and grow the gateway queue. Gateway pool
exhaustion can instead delay dispatch while already-dispatched processor requests
succeed. Examine span boundaries and event order rather than choosing the largest
metric. Consult retrieved runbook sections for signatures and disconfirming checks.
The diagnosis can describe a cause beyond the two legacy metric labels when cited
logs and traces support it. Never recommend automatically changing production.
