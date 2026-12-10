# Orders incident runbook

Version 2. Read-only diagnosis.

## Delayed order processing or pending orders exceeding SLA

Section ID: `RB-ORDERS-01/triage`

Use this section when investigating delayed order processing or pending orders exceeding sla. Bind each read to the alert’s application and incident ID. Obtain one observation per approved metric: worker_backlog. Interpret them as number of pending worker jobs. Record each ID, value and metric. Use the same incident window when the provider supplies window metadata. Current replays supply one aggregate and do not expose timestamps.

Read in profile order for the deterministic planner. The breach rules are worker_backlog > 80. Count a breach only after checking scope and cardinality.

Search phrases: deadline expired; request delay; incident intake.

## Orders worker backlog

Section ID: `RB-ORDERS-01/cause-1`

A pending queue of 105 jobs exceeds the threshold of 80 and supports an orders worker backlog. The queue reading establishes accumulation. Worker crashes, increased arrivals and slow downstream processing would require additional approved probes to distinguish.

Decision criteria for orders: worker_backlog > 80. A supported assessment requires exactly one breach across all configured probes, complete usable observations and no outstanding evidence gaps. Cite the observed evidence IDs, including the competing measurement when applicable.

Search phrases: fulfillment queue growing; unprocessed orders piling up.

## No configured threshold breached

Section ID: `RB-ORDERS-01/quiet`

For orders, the rules are worker_backlog > 80. If every required observation is present but none exceeds its threshold, record an inconclusive assessment. Equality counts as a non-breach. A measured zero is usable evidence. A normal aggregate cannot rule out a brief spike outside the measurement interval. Preserve the alert and measurements in the brief; do not label the incident resolved.

Search phrases: normal measurements; exactly at limit; equality; unexplained alert.

## Expected measurement absent

Section ID: `RB-ORDERS-01/missing`

For orders, request worker_backlog according to the available budget. If an attempted metric returns zero rows, identify the missing metric and record its evidence gap. Never substitute zero, a previous incident, or a runbook example. Continue other approved reads while budget remains. Even a breach elsewhere cannot establish a unique supported assessment with this gap. Hand off the scoped metric name for telemetry review.

Search phrases: empty result; no telemetry; no data returned.

## Multiple observations for one probe

Section ID: `RB-ORDERS-01/duplicate`

For orders, one scoped aggregate per probe is required. Two rows for the same requested metric are ambiguous even if both values agree. Do not average them, choose the newest without window metadata, or select one by evidence ID. Record the metric and the cardinality gap, continue remaining budgeted reads, and return inconclusive. Ask the telemetry owner to review aggregation and incident-window matching.

Search phrases: duplicate rows; conflicting samples; multiple aggregates.

## Assemble the incident brief

Section ID: `RB-ORDERS-01/handoff`

Record the orders alert, actual call count, measurements and evidence gaps. A supported brief cites the incident evidence used to compare worker_backlog. An inconclusive brief retains usable measurements and names the missing comparison or ambiguity. Runbook section IDs identify diagnostic guidance. Evidence IDs identify observations. Keep these references separate. Read-only investigation ends with the brief.

Search phrases: evidence citations; escalation notes; supported assessment.

## Degradation late in the alert window

Section ID: `RB-ORDERS-01/window-late`

Compare late observations with the baseline. A rising final gauge or enough slow latency events can move the incident aggregate above threshold. Use the competing metric where configured. The aggregate supports the profile diagnosis; timing alone cannot establish the causal sequence. In the orders profile the checks are worker_backlog > 80. Use observations for the alert’s incident and application only.

## Recovery before the window closes

Section ID: `RB-ORDERS-01/window-recovery`

An early count spike can clear before the final gauge sample. A single slow request among 20 can also leave nearest-rank p95 below threshold. A quiet aggregate leaves the configured cause inconclusive. Retain the raw series for a human reviewing a short-lived failure. In the orders profile the checks are worker_backlog > 80. Use observations for the alert’s incident and application only.

## Spike on the window boundary

Section ID: `RB-ORDERS-01/window-boundary`

The interval includes its start and excludes its end. A spike timestamped exactly at the end belongs to the next interval. Compare timestamps before interpreting a quiet aggregate. In the orders profile the checks are worker_backlog > 80. Use observations for the alert’s incident and application only.

## Telemetry gap during the alert

Section ID: `RB-ORDERS-01/window-gap`

Historical readings on either side of the window cannot fill a gap inside it. Omit the absent metric from the MCP replay. The agent should report the missing observation even when another metric is available. In the orders profile the checks are worker_backlog > 80. Use observations for the alert’s incident and application only.

## Sustained pressure across the window

Section ID: `RB-ORDERS-01/window-persistent`

Repeatedly elevated samples distinguish sustained pressure from a short excursion. For gauges use the last sample; for durations sort individual events and take nearest-rank p95. Compare all configured probes before selecting a cause. In the orders profile the checks are worker_backlog > 80. Use observations for the alert’s incident and application only.
