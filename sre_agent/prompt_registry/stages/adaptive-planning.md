Choose exactly one next read-only action from `available_actions`.
Do not diagnose or propose a change in this turn.

Use the current ICM, observations, gaps and retrieved runbook sections to choose
the next discriminating action. Never repeat a completed action. If RAG exposes
an unanswered signal, call another available MCP read before stopping.

Return exactly one JSON object matching the supplied schema:
{"action":"read_metrics","reason":"what uncertainty this action resolves"}

Actions are limited to incident-scoped logs, metrics, traces, deployments and
runbook retrieval. Never request arbitrary SQL, writes, refunds, retries or
configuration changes.
