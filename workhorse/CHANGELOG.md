# Workhorse changelog

## 0.1.0 (2026-12-16), Draft
- First version. Core prompt, 6 skills (intake, route, verify, approval-gate, lead-getter, content-repurposing), routing config with $0 daily cap, stdlib gate/router/ledger tool.
- Delegation limited to local subagents. TinCan, other-vendor workers: not yet.
- Tested: Python core and skill file structure (26 unit tests). Not tested: model behavior under the skills, anything on the VPS.
- Why $0 cap: owner set daily spend to 0, so paid executors are blocked and cannot be approved around.
