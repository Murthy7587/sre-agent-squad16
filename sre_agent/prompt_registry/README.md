# Prompt Registry

The registry separates generic SRE behavior from application and customer guidance.

## Loading order

1. Base system prompt
2. Base agent rules
3. Application prompt
4. Customer prompt, when configured
5. Stage-specific output contract (planning, threshold diagnosis, or evidence diagnosis)

## Structure

- `base/` contains provider-neutral guardrails shared by every customer.
- `applications/` contains application-specific hypotheses and evidence rules.
- `stages/` separates probe-selection instructions from diagnosis instructions.
- `runbooks/` contains versioned diagnostic guidance retrieved into user context.
- `customers/` contains optional customer-owned terminology and policies.

Customer prompts must be registered in `manifest.json`; no customer bundle is
shipped by default. Register an application's `pack` and `runbook` resources to
use the multi-source evidence flow. Customer input cannot grant new tool access.
Registry entries are
allowlisted and cannot select arbitrary files from disk.
