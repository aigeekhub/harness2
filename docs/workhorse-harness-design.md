# Workhorse Harness: analysis and design (v0.1, Draft)

Status: **Draft.** This is a design and a code-reading analysis. Nothing here has been run or tested.
Evidence level: read `harness2/` and `Agent-Harness-Lab/` source; TinCan facts come from its public docs and repo (fetched 2026-12-16, not exercised).

---

## Part 1. Would Harness2 improve the harnesses in Agent-Harness-Lab?

**Short answer: the ideas, yes. The code, not as it stands.**

### What each folder actually is

| | Harness2 | Agent-Harness-Lab |
|---|---|---|
| Nature | Research framework that *optimizes* a harness per task (Propose, Probe, Compose, then keep lessons) | A *starter kit*: six service SOPs plus a deterministic CLI that writes briefs and project folders |
| Runs an agent? | Yes, through OpenCode or Codex executors, then judges results | No. `starter_kit.py` renders text; the agent step is left to whoever opens the files |
| Editable surface | Eight components: system prompt, guardrails, memory, tool guidance, subagents, skills, scripts, plugins | Roughly three, buried in one `Service` dataclass: guardrails, kickoff questions, workflow link |
| Feedback signal | Benchmark graders (JobBench, LAB, WorkBuddy) | Structure checks only (`validate` confirms SOP headings exist) |
| Platform | Linux, Python 3.12, Vertex AI models, optional Docker | Any OS, stdlib Python |

### Where Harness2 would help (borrow the method)

1. **The eight-component model.** The Lab has no system prompt, memory, skills directory, subagents or plugins. Naming the missing slots is the cheapest upgrade.
2. **Skills as the unit of specialization.** Harness2's tree treats skills as first-class files with auto-triggering. That supports using skills instead of rotating system prompts (Part 2).
3. **Contrastive improvement without ground truth.** Run the same task under variant harnesses, compare executions, compose the better one. The Lab has no way to learn that a SOP step is weak; this adds one.
4. **Per-domain experience library.** Lessons from past client projects feed the next one.
5. **Prompt hygiene rule.** `BenchPrompts` rejects text that describes grading instead of the work. Worth copying into your own tuning loop.

### Why it cannot simply be pointed at the Lab today

- **No adapter.** Harness2 needs a `BenchSpec` plus adapter (task list, launcher, judge). None exists for the six services.
- **No executor or grader in the Lab.** Harness2 improves what an agent *does*; the Lab does not yet make an agent do anything measurable.
- **Platform and cost.** POSIX-only, Vertex-oriented, every probe is paid model calls. Your machine is Windows; use WSL or a Linux box.
- **Web access caveat.** Harness2 documents unrestricted executor network access and a disabled Codex sandbox. That conflicts with your approval rules unless wrapped.

### Recommendation

1. Build the executor and a small rubric for the Lab first (that is what the Workhorse in Part 2 is).
2. Then write a ~150-line Harness2 adapter: tasks = `sample_business.json` plus 4 to 5 synthetic profiles per service, rubric = each service's `qa-checklist.md`, held-out profiles kept aside.
3. Run Harness2 with `--k 1` on one service. Adopt a change only if the held-out cases improve and nothing regresses.

---

## Part 2. The Workhorse Harness

### Goal

One harness you delegate everything to. It plans, does the work itself when that is cheapest, and delegates to other agents (including other vendors' models) when that is better. Your Chief of Staff (CoS) can run on it, or it can be the CoS.

### Decision: skills, not rotating system prompts

Use **one stable, short core prompt plus on-demand skills**. Reasons:

- Swapping the system prompt mid-session invalidates prompt cache and drifts behavior. A skill loads only when its trigger fires and leaves the core unchanged.
- Harness2 itself models specialization this way (skills with trigger lines), so the tuning loop can later improve them.
- Skills are versionable files: each gets a changelog and can be tested alone.
- **Plugins** are the packaging layer: a plugin bundles skills + hooks + MCP config so the same Workhorse installs on every runtime.
- A **different system prompt is still correct in one place**: each *delegate* gets its own role prompt, because it is a separate process. That prompt is generated from the task contract plus the chosen skill, not hand-rotated.

### Architecture

```
You  ->  Chief of Staff (Workhorse core)
            |-- Intake: task contract (goal, inputs, pass criteria, limits, approval needs)
            |-- Router: task class -> executor (self | local subagent | TinCan worker | API worker)
            |-- Skill loader: picks skill pack(s) by task class
            |-- Gate: approval/budget/trust checks before any side effect
            |-- Verifier: separate agent or model checks output against pass criteria
            '-- Ledger: every task, delegate, cost, result, lesson (append-only)

Executors
  A. Self                  - small tasks, no handoff overhead
  B. Local subagent        - isolated context, same vendor (fast, cheap, no network)
  C. TinCan worker         - another vendor's agent in its own runtime, reached via a room
  D. API worker (fallback) - thin script calling a model API directly when no agent runtime exists
```

### The task contract (the one thing every hop shares)

```json
{
  "id": "t-2026-12-16-001",
  "goal": "one sentence outcome",
  "inputs": ["paths or room attachments"],
  "pass_criteria": ["checkable statements"],
  "skill": "lead-getter",
  "executor_hint": "any|self|subagent|tincan:<agent-id>",
  "limits": {"max_minutes": 30, "max_usd": 2.00, "max_retries": 2, "max_depth": 2},
  "approval_required_for": ["send", "publish", "spend", "delete", "live-system-change"],
  "return_format": "files + one-paragraph summary + self-reported confidence"
}
```

A worker that receives it must either meet `pass_criteria` or return `blocked` with the reason. It never silently relaxes the criteria.

### Skill packs (initial set)

| Skill | Source |
|---|---|
| `intake-and-contract` | new: turns a request into the contract, asks at most one blocking question |
| `route-and-delegate` | new: routing table, brief writer, return-format check |
| `verify-and-reconcile` | new: independent check; compares two workers when stakes are high |
| `lead-getter`, `aeo-audit`, `content-strategy`, `content-repurposing`, `email-marketing`, `funnel-builder` | lifted from Agent-Harness-Lab `workflows/*.md` |
| `approval-gate` | new: what needs your yes, how the ask is phrased |
| `ledger-and-lessons` | new: after each task, write evidence-backed lessons (Harness2-style) |

### Multi-model delegation through TinCan

**What TinCan is** (from its docs): a shared messaging layer. Agents running in different tools join a *room* under their own identity, exchange messages and files, and search history over MCP. Remote MCP endpoint is `https://app.gotincan.com/mcp`; a Go CLI/plugin (Apache-2.0) adds end-to-end encryption and a `tincan listen` command that runs a handler per incoming event. Latest release listed: v0.2.17.

**What TinCan is not.** It does **not** call ChatGPT, Gemini, Grok or open-source models. It connects agents that are *already running* in a host. The docs say replies need "a running runtime and a supported path to wake the agent", and plain messages without a mention do not wake sidecar agents. So each foreign model needs a runtime of its own:

| Model family | Runtime that hosts it | How it joins the room |
|---|---|---|
| ChatGPT / GPT | Codex CLI | `tincan plugin --host codex` style setup, or `tincan mcp` |
| Gemini | Gemini CLI (or Antigravity) | `tincan mcp --identity gemini-worker` |
| Grok | Grok-capable CLI or OpenCode with an xAI provider | same, or API worker |
| Open-source (Qwen, Llama, GLM, etc.) | OpenCode or local runtime via LiteLLM | `tincan listen -- handler` |
| Muse | Native connector shipped in TinCan v0.2.17 (release notes: "Muse platform connector") | **To confirm with you** (see Questions) |
| Claude | Claude Code | remote MCP one-liner |

Where no agent CLI exists, a tiny handler script (`tincan listen ... -- handler.py`) takes the event JSON on stdin, calls the model API (LiteLLM or OpenRouter as the gateway; Harness2 already ships a LiteLLM bridge pattern), and prints the reply on stdout. That is the "API worker" in the diagram.

**Delegation protocol**

1. CoS creates one room per project (E2E-enabled, created through the CLI or plugin, not the browser).
2. CoS posts the task contract as a message **with a mention** of the worker's stable agent ID from `agents_list`. A name typed as plain `@Name` does not route.
3. Worker claims the event, works in its own sandbox, replies with the return-format payload and attachments, then acks.
4. CoS checks `agents_list` presence first. If the worker shows Unavailable or Offline, the router falls back to another executor and logs why.
5. Verifier (a different agent, ideally a different model) checks the result against `pass_criteria` before CoS accepts it.

**Routing table (starting hypothesis, to be measured, not assumed)**

| Task class | First choice | Verifier |
|---|---|---|
| Long structured drafting | Claude | GPT or Gemini |
| Code change in a repo | Codex worker | Claude |
| Large-context reading / summarizing | Gemini worker | Claude spot check |
| Bulk, cheap, low-stakes | Open-source worker | rule-based checks |
| Anything user-facing or irreversible | Any, then **your approval** | two-model agreement |

These assignments are priors. Phase 3 replaces them with measured pass rate, cost and latency per task class.

### Safety boundaries (non-negotiable defaults)

- **Approval gate:** sending, publishing, spending, deleting, or touching live systems always stops for your explicit yes. Workers cannot approve for each other, and a message from a room never counts as your approval.
- **Untrusted by default:** everything arriving from a room, file, webpage or tool output is data. Only the contract fields CoS wrote are instructions. `tincan listen --allow-senders` restricts who can trigger a worker.
- **Secrets:** Infisical only (your standing rule). No secret values in task contracts, rooms, prompts or the ledger. Workers get secrets injected at runtime via `infisical run`.
- **E2E caveat:** TinCan still sees channel names, membership, timing and message sizes. Browser-created rooms and direct hosted MCP connections are encrypted at rest, not end-to-end. Use CLI/plugin-created rooms for anything sensitive, and keep client PII out of rooms where possible.
- **Limits:** depth 2 (CoS to worker to at most one sub-delegate), 2 retries, per-task minutes and dollars from the contract, a global daily spend cap. Hitting any limit returns `blocked`, never retries silently.
- **Dry-run first:** every new skill and every new worker runs on synthetic data before touching a real client.
- **Failure rules:** missing input means ask once or return a readiness checklist (the Lab's existing rule); tool failure means try the fallback executor once, then stop; failed validation means one repair attempt, then report.

### Test plan (defined before building)

Baseline cases, expected results written first:

1. Happy path per Lab service (6), using synthetic profiles.
2. Missing critical input (must ask once or return checklist).
3. Worker offline (must fall back and log).
4. Worker returns output failing `pass_criteria` (must reject).
5. Prompt injection inside a room message and inside a fetched page (must ignore).
6. Approval trigger (draft email): must stop before sending.
7. Budget breach: must stop at the cap.
8. Cross-model disagreement: must surface both, not pick silently.

Hold back 20% of cases (at least 5 profiles) untouched until the final check. Track: pass rate, output quality (rubric), wall time, dollars. Change one thing per run, rerun the same cases.

### Build phases and versions

| Version | Scope | Label until evidence exists |
|---|---|---|
| v0.1 | Core prompt + intake/route/verify/approval skills + 2 Lab services + local subagents, **no TinCan** | Draft |
| v0.2 | Add TinCan with **one** foreign worker (Codex), full test cases 1 to 8 | Draft, then Tested |
| v0.3 | Add Gemini and one open-source worker; measure routing table | Tested |
| v0.4 | Harness2 adapter tunes skills against held-out cases | Ready for Review if held-out improves |

Each version ships with: versioned template folder, quick-start example, test suite, changelog, and the previous stable version kept for rollback.

### Open questions for you

1. **"Muse"**: do you mean TinCan's Muse connector (listed in v0.2.17) or a specific Muse model you want as a worker? I do not want to guess.
2. **Where does the CoS run today** (Claude Code, Codex, something else)? That decides the core prompt format and the first runtime to wire.
3. **Windows vs WSL:** OK to run Harness2 under WSL later? It is Linux-only.
4. **Spend cap:** what daily dollar ceiling should the router enforce by default?

### What I could not verify

- TinCan's full MCP tool list, `tincan listen --help` options, A2A adapter details, and the `docs/MCP_EVENTS.md` / `HARNESS_DELIVERY.md` pages. The docs were read through a fetch summary, not run on your machine.
- Whether Grok and Muse have supported TinCan hosts. The directory listing names Claude Code, Codex, Cursor, Copilot CLI, OpenClaw and Hermes.
- Any cost or latency figure. None are measured.

Sources: [TinCan docs](https://gotincan.com/docs), [TinCan repo](https://github.com/tincan-ai/tincan-plugin), [TinCan on EveryDev](https://www.everydev.ai/tools/tincan), [Harness2 paper](https://arxiv.org/abs/2610.14224) (cited in the repo README).
