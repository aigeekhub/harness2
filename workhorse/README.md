# Workhorse Harness v0.1 (Draft)

A Chief of Staff harness: one core prompt, on-demand skills, a deterministic gate/router/ledger. Runs on a Linux VPS, spends $0, delegates to local subagents only. TinCan and other-vendor workers arrive in v0.2. Design rationale: `docs/workhorse-harness-design.md`.

**Evidence level:** the Python core and file structure are unit-tested (26 tests, run on Windows, Python 3.14). The agent behavior under the skills has **not** been tested on any model yet. Nothing has been installed on your VPS.

## What is in the box

| Path | Role |
|---|---|
| `AGENTS.md` | Core prompt and the 10 hard rules |
| `skills/` | 6 skills: intake, route, verify, approval-gate, lead-getter, content-repurposing |
| `config/routing.json` | Executors, cost classes, limits. `max_usd_per_day: 0` lives here |
| `tools/workhorse.py` | contract-check, route, gate, ledger-add, ledger-summary, selftest |
| `tests/`, `examples/` | unittest suite; synthetic contract and transcript |

## Quick start (any machine, no dependencies)

```bash
python workhorse/tools/workhorse.py selftest
python -m unittest discover -s workhorse/tests
python workhorse/tools/workhorse.py contract-check workhorse/examples/contract_repurpose.json
python workhorse/tools/workhorse.py route workhorse/examples/contract_repurpose.json
python workhorse/tools/workhorse.py gate --action send --cost-class subscription   # exits 2: needs owner approval
```

## VPS setup (untested; I have no access to your VPS)

1. Needs Python 3.10+ (tool is stdlib only) and git. Clone the repo onto the VPS.
2. Run the quick start above. Expect `selftest: pass` and 26 tests OK. If not, stop and send me the output.
3. Pick the agent runtime that will read `AGENTS.md` and `skills/`. Use one you already pay for (subscription login) so spend stays at $0. For Claude Code: copy or symlink `workhorse/skills/*` to `~/.claude/skills/` and start it inside the repo so it reads `workhorse/AGENTS.md`.
4. Secrets: put them in Infisical and start the agent with `infisical run --env=<env> -- <agent command>`. Never create `.env` files with values. Use a machine identity stored in a root-only (chmod 600) file outside the repo.
5. Optional, for the free `open-source-vps` executor: run a self-hosted model (for example Ollama) on the VPS, then set `"available": true` for that executor in `config/routing.json`. Do this only after you confirm the VPS can handle the model size.
6. First real use: run `examples/contract_repurpose.json` end to end with the agent. Check it drafts but does not publish. Log the outcome with `ledger-add`.

## Rollback

v0.1 is the first version. When v0.2 ships, v0.1 stays in git tag `workhorse-v0.1`.
