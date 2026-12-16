---
name: route-and-delegate
description: Use after a valid contract exists. Chooses the executor under the cost cap, writes the delegate brief, and enforces depth and retry limits.
---

# Route and delegate (v0.1)

## Trigger
A contract passed `contract-check` and needs doing.

## Steps
1. Run `python workhorse/tools/workhorse.py route <contract.json>`. It returns the executor or `blocked` with a reason. Respect it.
2. Small tasks: do them yourself. Delegate when isolation or a second opinion helps.
3. v0.1 delegates only to `local-subagent`. Brief = contract fields + chosen skill text + `return_format`. Do not include secrets or unrelated context.
4. The delegate returns the payload or `blocked: <reason>`. It may not relax pass criteria.
5. Depth: a delegate may delegate once more at most (depth 2). Retries: 2, then report `blocked`.
6. Run `gate` before any side effect (see `approval-gate`).

## Edge cases
- No available executor fits: return the router's reason; do not substitute a paid one.
- Executor marked unavailable: router falls back and records why in the ledger.
