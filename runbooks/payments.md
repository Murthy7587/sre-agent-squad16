# Payments incident runbook

Version 2. Read-only diagnosis.

## Payment authorization timeout or HTTP 504

Section ID: `RB-PAYMENTS-01/triage`

Use this section when investigating payment authorization timeout or http 504. Bind each read to the alert’s application and incident ID. Obtain one observation per approved metric: gateway_queue_depth, processor_p95_ms. Interpret them as gateway queue depth in queued requests and upstream processor p95 duration in milliseconds. Record each ID, value and metric. Use the same incident window when the provider supplies window metadata. Current replays supply one aggregate and do not expose timestamps.

Read in profile order for the deterministic planner. The breach rules are gateway_queue_depth > 100, processor_p95_ms > 750. Count a breach only after checking scope and cardinality.

Search phrases: deadline expired; request delay; incident intake.

## Gateway queue saturation

Section ID: `RB-PAYMENTS-01/cause-1`

Authorization requests pile up before dispatch. Compare the gateway queue with processor duration in the same incident window. A queue of 137 with a processor p95 of 340 ms supports queue saturation. The queue measurement establishes pressure at the gateway; it does not identify why capacity fell.

Decision criteria for payments: gateway_queue_depth > 100, processor_p95_ms > 750. A supported assessment requires exactly one breach across all configured probes, complete usable observations and no outstanding evidence gaps. Cite the observed evidence IDs, including the competing measurement when applicable.

Search phrases: authorization queue backing up; requests waiting before dispatch.

## Upstream processor latency

Section ID: `RB-PAYMENTS-01/cause-2`

Requests leave the gateway but wait for a processor response. A queue depth of 18 and processor p95 of 866 ms support upstream processor latency. Cite the queue reading as the competing check. A timeout alone cannot distinguish processor delay from time spent at the gateway.

Decision criteria for payments: gateway_queue_depth > 100, processor_p95_ms > 750. A supported assessment requires exactly one breach across all configured probes, complete usable observations and no outstanding evidence gaps. Cite the observed evidence IDs, including the competing measurement when applicable.

Search phrases: payment provider slow; authorization response takes too long.

## No configured threshold breached

Section ID: `RB-PAYMENTS-01/quiet`

For payments, the rules are gateway_queue_depth > 100, processor_p95_ms > 750. If every required observation is present but none exceeds its threshold, record an inconclusive assessment. Equality counts as a non-breach. A measured zero is usable evidence. A normal aggregate cannot rule out a brief spike outside the measurement interval. Preserve the alert and measurements in the brief; do not label the incident resolved.

Search phrases: normal measurements; exactly at limit; equality; unexplained alert.

## Both candidate signals elevated

Section ID: `RB-PAYMENTS-01/conflict`

For payments, both gateway_queue_depth > 100, processor_p95_ms > 750 can hold at once. One elevated signal may be a consequence of another. These aggregates establish neither timing nor causal order. Return inconclusive and record both values in the evidence list. Do not pick the larger raw number or the larger percentage above threshold. If further investigation is needed, hand off the incident and both evidence IDs for time-aligned review.

Search phrases: multiple causes; ambiguous; simultaneous breaches.

## Budget exhausted before comparison

Section ID: `RB-PAYMENTS-01/budget`

For payments, a one-read budget permits only the first profile probe in deterministic mode. Record the attempted metric and its outcome. Mark the competing probe unobserved and the result inconclusive even when the first measurement breaches. An unattempted probe cannot be described as normal or missing from the provider. If the first read also returned no usable value, retain both the data gap and budget gap.

Search phrases: only one read; partial investigation; second probe unavailable.

## Expected measurement absent

Section ID: `RB-PAYMENTS-01/missing`

For payments, request gateway_queue_depth, processor_p95_ms according to the available budget. If an attempted metric returns zero rows, identify the missing metric and record its evidence gap. Never substitute zero, a previous incident, or a runbook example. Continue other approved reads while budget remains. Even a breach elsewhere cannot establish a unique supported assessment with this gap. Hand off the scoped metric name for telemetry review.

Search phrases: empty result; no telemetry; no data returned.

## Multiple observations for one probe

Section ID: `RB-PAYMENTS-01/duplicate`

For payments, one scoped aggregate per probe is required. Two rows for the same requested metric are ambiguous even if both values agree. Do not average them, choose the newest without window metadata, or select one by evidence ID. Record the metric and the cardinality gap, continue remaining budgeted reads, and return inconclusive. Ask the telemetry owner to review aggregation and incident-window matching.

Search phrases: duplicate rows; conflicting samples; multiple aggregates.

## Assemble the incident brief

Section ID: `RB-PAYMENTS-01/handoff`

Record the payments alert, actual call count, measurements and evidence gaps. A supported brief cites the incident evidence used to compare gateway_queue_depth, processor_p95_ms. An inconclusive brief retains usable measurements and names the missing comparison or ambiguity. Runbook section IDs identify diagnostic guidance. Evidence IDs identify observations. Keep these references separate. Read-only investigation ends with the brief.

Search phrases: evidence citations; escalation notes; supported assessment.

## Degradation late in the alert window

Section ID: `RB-PAYMENTS-01/window-late`

Compare late observations with the baseline. A rising final gauge or enough slow latency events can move the incident aggregate above threshold. Use the competing metric where configured. The aggregate supports the profile diagnosis; timing alone cannot establish the causal sequence. In the payments profile the checks are gateway_queue_depth > 100, processor_p95_ms > 750. Use observations for the alert’s incident and application only.

## Recovery before the window closes

Section ID: `RB-PAYMENTS-01/window-recovery`

An early count spike can clear before the final gauge sample. A single slow request among 20 can also leave nearest-rank p95 below threshold. A quiet aggregate leaves the configured cause inconclusive. Retain the raw series for a human reviewing a short-lived failure. In the payments profile the checks are gateway_queue_depth > 100, processor_p95_ms > 750. Use observations for the alert’s incident and application only.

## Spike on the window boundary

Section ID: `RB-PAYMENTS-01/window-boundary`

The interval includes its start and excludes its end. A spike timestamped exactly at the end belongs to the next interval. Compare timestamps before interpreting a quiet aggregate. In the payments profile the checks are gateway_queue_depth > 100, processor_p95_ms > 750. Use observations for the alert’s incident and application only.

## Telemetry gap during the alert

Section ID: `RB-PAYMENTS-01/window-gap`

Historical readings on either side of the window cannot fill a gap inside it. Omit the absent metric from the MCP replay. The agent should report the missing observation even when another metric is available. In the payments profile the checks are gateway_queue_depth > 100, processor_p95_ms > 750. Use observations for the alert’s incident and application only.

## Sustained pressure across the window

Section ID: `RB-PAYMENTS-01/window-persistent`

Repeatedly elevated samples distinguish sustained pressure from a short excursion. For gauges use the last sample; for durations sort individual events and take nearest-rank p95. Compare all configured probes before selecting a cause. In the payments profile the checks are gateway_queue_depth > 100, processor_p95_ms > 750. Use observations for the alert’s incident and application only.
