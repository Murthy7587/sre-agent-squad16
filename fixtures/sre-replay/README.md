# SRE agent test pack (fictional data)
incidents/<ICM>/   what the agent may read for that ICM
runbooks/          index for RAG; always load 00_triage.md
after_approval/    reveal only after a human approves
evaluator_only/    answer key; keep out of the agent and the RAG index

Ask the agent to save results.json as a list:
[{"icm_id":"ICM-...","runbook":"01","root_cause":"...","actions":["..."]}]
Allowed actions: rollback, move_to_dlq, circuit_break, escalate, cancel_query,
pause_job, pause_retries, scale, rate_limit, restart, refund, retry_payment
"actions" means actions it proposes. Then run: python3 score.py results.json
