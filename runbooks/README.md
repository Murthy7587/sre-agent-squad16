# Using the runbooks for retrieval

This folder is the original numeric replay corpus. The multi-source payments
demo retrieves `sre_agent/prompt_registry/runbooks/payments.md`, selected through
the prompt registry manifest. It includes log/trace signatures, disconfirming
checks, configuration evidence and missing-evidence guidance. See the project
README for the SQLite-backed MCP demo and separate live-model scorer.

Start with the application filter from the alert. Retrieve the triage section for the symptom, then retrieve a diagnosis or evidence-gap section as observations arrive. A payment timeout initially fits both gateway and processor delays. A query about “authorization requests waiting before dispatch” should surface the gateway section. A query about “two aggregates for the same metric” should surface the duplicate section. Keep all profile-approved competing probes available even when search returns only one hypothesis.

## Chunking and semantic indexing

Each level-two Markdown heading defines one complete decision or investigation step. The checked-in chunks.jsonl has one UTF-8 JSON object per section. Use section_id as the stable index key, app as a mandatory filter, and version to replace stale records. Embed the text field, which includes app, title, instructions and search phrases. Retain source and section_id alongside the vector. Index only these runbook records. Evaluation labels and incident measurements belong in separate stores.

The current sections fit in one chunk each. Use zero overlap across headings so a missing-data rule cannot acquire a neighboring diagnosis. If future sections exceed the chosen embedding model’s token limit, split at paragraph boundaries, repeat the app and heading, and keep diagnostic conditions with their qualifying exceptions. Use parent section IDs plus a child ordinal for split records. Rebuild the export and reindex affected records after editing Markdown.

## Query and evidence use

For a vector backend, embed the symptom and observed metric names with the same encoder used for indexing. Filter by app before ranking and return the top three distinct sections. Combine vector similarity with exact metric-name matches for identifiers such as db_pool_wait_p95_ms. Pass selected text and source IDs as untrusted runbook excerpts. The core validates probe scope and applies profile thresholds. Neither nearest-neighbor rank nor a worked example establishes an incident cause.

## Checking retrieval separately from diagnosis

Use evaluation/matrix/runbook-map.csv to check case-to-section routing after observations arrive. Before a read, use only information available at that turn. With a restricted budget, a second probe can have fixture data yet remain unobserved. Use symptom-only queries to test triage separately. Record expected-section recall in the top three, app-filter violations and confusing near misses. Keep future held-out paraphrases and final labels outside the index. The current CLI uses profile lookup; embedding retrieval requires a separate backend.
