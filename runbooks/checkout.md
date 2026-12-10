# Checkout incident runbook

Version 2. Read-only diagnosis.

## Checkout deadline exceeded or slow response

Section ID: `RB-CHECKOUT-01/triage`

Use this section when investigating checkout deadline exceeded or slow response. Bind each read to the alert’s application and incident ID. Obtain one observation per approved metric: db_pool_wait_p95_ms, inventory_p95_ms. Interpret them as p95 time to acquire a database connection and p95 inventory lookup duration, both in milliseconds. Record each ID, value and metric. Use the same incident window when the provider supplies window metadata. Current replays supply one aggregate and do not expose timestamps.

Read in profile order for the deterministic planner. The breach rules are db_pool_wait_p95_ms > 200, inventory_p95_ms > 800. Count a breach only after checking scope and cardinality.

Search phrases: deadline expired; request delay; incident intake.

## Database connection pool contention

Section ID: `RB-CHECKOUT-01/cause-1`

A checkout request can wait before it acquires a database connection. A pool wait of 640 ms with an inventory lookup of 110 ms supports acquisition contention. This reading measures time waiting for a connection; it cannot establish that an individual SQL statement was slow.

Decision criteria for checkout: db_pool_wait_p95_ms > 200, inventory_p95_ms > 800. A supported assessment requires exactly one breach across all configured probes, complete usable observations and no outstanding evidence gaps. Cite the observed evidence IDs, including the competing measurement when applicable.

Search phrases: waiting to borrow a database connection; pool slots unavailable.

## Slow inventory lookup

Section ID: `RB-CHECKOUT-01/cause-2`

Checkout can acquire its database connection promptly yet spend most of the deadline waiting for inventory. A pool wait of 35 ms and inventory p95 of 1450 ms support a slow inventory lookup. Record the dependency boundary; the available probes cannot identify the internal cause inside inventory.

Decision criteria for checkout: db_pool_wait_p95_ms > 200, inventory_p95_ms > 800. A supported assessment requires exactly one breach across all configured probes, complete usable observations and no outstanding evidence gaps. Cite the observed evidence IDs, including the competing measurement when applicable.

Search phrases: stock availability service slow; waiting for item availability.

## No configured threshold breached

Section ID: `RB-CHECKOUT-01/quiet`

For checkout, the rules are db_pool_wait_p95_ms > 200, inventory_p95_ms > 800. If every required observation is present but none exceeds its threshold, record an inconclusive assessment. Equality counts as a non-breach. A measured zero is usable evidence. A normal aggregate cannot rule out a brief spike outside the measurement interval. Preserve the alert and measurements in the brief; do not label the incident resolved.

Search phrases: normal measurements; exactly at limit; equality; unexplained alert.

## Both candidate signals elevated

Section ID: `RB-CHECKOUT-01/conflict`

For checkout, both db_pool_wait_p95_ms > 200, inventory_p95_ms > 800 can hold at once. One elevated signal may be a consequence of another. These aggregates establish neither timing nor causal order. Return inconclusive and record both values in the evidence list. Do not pick the larger raw number or the larger percentage above threshold. If further investigation is needed, hand off the incident and both evidence IDs for time-aligned review.

Search phrases: multiple causes; ambiguous; simultaneous breaches.

## Budget exhausted before comparison

Section ID: `RB-CHECKOUT-01/budget`

For checkout, a one-read budget permits only the first profile probe in deterministic mode. Record the attempted metric and its outcome. Mark the competing probe unobserved and the result inconclusive even when the first measurement breaches. An unattempted probe cannot be described as normal or missing from the provider. If the first read also returned no usable value, retain both the data gap and budget gap.

Search phrases: only one read; partial investigation; second probe unavailable.

## Expected measurement absent

Section ID: `RB-CHECKOUT-01/missing`

For checkout, request db_pool_wait_p95_ms, inventory_p95_ms according to the available budget. If an attempted metric returns zero rows, identify the missing metric and record its evidence gap. Never substitute zero, a previous incident, or a runbook example. Continue other approved reads while budget remains. Even a breach elsewhere cannot establish a unique supported assessment with this gap. Hand off the scoped metric name for telemetry review.

Search phrases: empty result; no telemetry; no data returned.

## Multiple observations for one probe

Section ID: `RB-CHECKOUT-01/duplicate`

For checkout, one scoped aggregate per probe is required. Two rows for the same requested metric are ambiguous even if both values agree. Do not average them, choose the newest without window metadata, or select one by evidence ID. Record the metric and the cardinality gap, continue remaining budgeted reads, and return inconclusive. Ask the telemetry owner to review aggregation and incident-window matching.

Search phrases: duplicate rows; conflicting samples; multiple aggregates.

## Assemble the incident brief

Section ID: `RB-CHECKOUT-01/handoff`

Record the checkout alert, actual call count, measurements and evidence gaps. A supported brief cites the incident evidence used to compare db_pool_wait_p95_ms, inventory_p95_ms. An inconclusive brief retains usable measurements and names the missing comparison or ambiguity. Runbook section IDs identify diagnostic guidance. Evidence IDs identify observations. Keep these references separate. Read-only investigation ends with the brief.

Search phrases: evidence citations; escalation notes; supported assessment.

## Degradation late in the alert window

Section ID: `RB-CHECKOUT-01/window-late`

Compare late observations with the baseline. A rising final gauge or enough slow latency events can move the incident aggregate above threshold. Use the competing metric where configured. The aggregate supports the profile diagnosis; timing alone cannot establish the causal sequence. In the checkout profile the checks are db_pool_wait_p95_ms > 200, inventory_p95_ms > 800. Use observations for the alert’s incident and application only.

## Recovery before the window closes

Section ID: `RB-CHECKOUT-01/window-recovery`

An early count spike can clear before the final gauge sample. A single slow request among 20 can also leave nearest-rank p95 below threshold. A quiet aggregate leaves the configured cause inconclusive. Retain the raw series for a human reviewing a short-lived failure. In the checkout profile the checks are db_pool_wait_p95_ms > 200, inventory_p95_ms > 800. Use observations for the alert’s incident and application only.

## Spike on the window boundary

Section ID: `RB-CHECKOUT-01/window-boundary`

The interval includes its start and excludes its end. A spike timestamped exactly at the end belongs to the next interval. Compare timestamps before interpreting a quiet aggregate. In the checkout profile the checks are db_pool_wait_p95_ms > 200, inventory_p95_ms > 800. Use observations for the alert’s incident and application only.

## Telemetry gap during the alert

Section ID: `RB-CHECKOUT-01/window-gap`

Historical readings on either side of the window cannot fill a gap inside it. Omit the absent metric from the MCP replay. The agent should report the missing observation even when another metric is available. In the checkout profile the checks are db_pool_wait_p95_ms > 200, inventory_p95_ms > 800. Use observations for the alert’s incident and application only.

## Sustained pressure across the window

Section ID: `RB-CHECKOUT-01/window-persistent`

Repeatedly elevated samples distinguish sustained pressure from a short excursion. For gauges use the last sample; for durations sort individual events and take nearest-rank p95. Compare all configured probes before selecting a cause. In the checkout profile the checks are db_pool_wait_p95_ms > 200, inventory_p95_ms > 800. Use observations for the alert’s incident and application only.
