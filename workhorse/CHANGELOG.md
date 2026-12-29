# Workhorse changelog

## 0.4.0 (2026-12-29), Draft
- Added the VPS maintainer: `tools/vps.py`, `config/vps.json`, `skills/vps-maintainer`, `scripts/vps.ps1`. One plain-language request in, a cited report out (answer, findings, proposed actions, needs-approval, not-checked).
- Safety by construction: only named read-only probes run, each checked by an allow-list in code (no writes, restarts, installs, secret paths, unlisted sudo). The model gets text only; nothing it writes is executed. Changes stay proposals for the owner.
- Optional `config/vps-sudoers.example`: four fixed read-only root commands. Not installed; probes needing it report `skipped` until the owner installs it.
- Live check, owner's server, read-only, $0 (subscription CLI profile): health plus the agent-CLI sandbox failure. Root cause found: Ubuntu 24.04 AppArmor user-namespace restriction blocks bubblewrap. Fix proposed, not applied.
- Tests: new offline suite for the maintainer; 80 total, all pass. Bug found and fixed by the live run: Windows text mode sent CRLF to the remote shell, so every probe came back empty.
- Not done: any change on the server; narrow sudo install; running probes as a scheduled health check; a verified second party for reports.

## 0.3.0 (2026-12-29), Draft
- `tools/job.py repurpose <file|->`: one command for a draft-only content job. Checks the contract and cost gate, saves drafts to git-ignored `outputs/`, writes the ledger (`drafted`, unverified).
- `scripts/wh.ps1`: run a job from a Windows PC and bring the drafts back.
- Tests: 5 new.
- Not done: independent verification of drafts; any publishing.

## 0.2.0 (2026-12-20), Draft
- Owner-approved (typed "GO"). Added `tools/delegate.py`: transport interface, loopback transport, fail-closed real-transport stub, presence check, sender allow-list, reply validation, bounded retries, fallback.
- New approval action `delegate-out` for anything that leaves this host. Worker executors ship disabled with placeholders.
- Tests: 17 new (worker offline, injection text in reply, unlisted sender, invalid reply, retry bound, secrets, paid blocked, approval). 60 total pass.
- Not done: any contact with the hosted service; real worker wake path; cross-model disagreement handling (v0.3).

## 0.1.2 (2026-12-19), Draft
- First live check, owner-approved: `command` adapter against a subscription-backed agent CLI, $0. Passed (token round-trip, 4.5 s).
- Added git-ignored `config/providers.local.json` overlay (merged over `providers.json`) so machine-specific profiles never enter the repo.
- `command` adapter gains a `{system}` argv placeholder. Without it a system instruction folded into stdin lost to an injection-style user prompt in the live test; with it the system role held.
- Documented the isolation flags needed when the CLI is started from inside another agent session (it hung >120 s with defaults).
- 43 unit tests (+3). Not tested: VPS, other CLIs, network API endpoints.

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
