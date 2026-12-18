# Workhorse changelog

## 0.1.1 (2026-12-17), Draft
- Owner requirement: no provider hardcoded anywhere. Added `tools/providers.py` (one adapter interface, four wire-format adapters) and `config/providers.json` (profiles). Provider, model and endpoint are chosen by `WORKHORSE_PROVIDER`, `WORKHORSE_MODEL`, `WORKHORSE_BASE_URL` or the profile.
- New CLI commands: `provider-list`, `provider-check`, `ask`. Every `ask` goes through the cost gate; `paid` profiles stay blocked at the $0 cap.
- Routing executors renamed to neutral ids; executors bound to a profile take that profile's cost class.
- Added core rule 11 (provider-neutral). Test fails if any provider name appears in prompts, skills, code, config or examples.
- Tested: 40 unit tests incl. swapping backends by env only against a local fake server. Not tested: any real provider endpoint.

## 0.1.0 (2026-12-16), Draft
- First version. Core prompt, 6 skills (intake, route, verify, approval-gate, lead-getter, content-repurposing), routing config with $0 daily cap, stdlib gate/router/ledger tool.
- Delegation limited to local subagents. TinCan, other-vendor workers: not yet.
- Tested: Python core and skill file structure (26 unit tests). Not tested: model behavior under the skills, anything on the VPS.
- Why $0 cap: owner set daily spend to 0, so paid executors are blocked and cannot be approved around.
