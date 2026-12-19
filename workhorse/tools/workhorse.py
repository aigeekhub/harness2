#!/usr/bin/env python3
"""Workhorse v0.1 deterministic core: contract check, router, approval/cost gate, ledger.

Stdlib only. No network. No secrets are read or stored. Exit code 0 = ok/allowed,
2 = invalid/denied/blocked, 1 = usage or I/O error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

import providers  # noqa: E402  (sibling module; provider-neutral adapters)

DEFAULT_CONFIG = ROOT / "config" / "routing.json"
DEFAULT_LEDGER = ROOT / ".ledger" / "ledger.jsonl"

REQUIRED_FIELDS = (
    "id", "origin", "goal", "inputs", "pass_criteria", "task_class",
    "skill", "limits", "approval_required_for", "return_format",
)
VALID_ORIGINS = ("owner", "cos")
SAFE_ACTIONS = ("read", "draft", "write-local", "model-call")
COST_ORDER = {"free": 0, "subscription": 1, "paid": 2}

SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\b(password|passwd|api[_-]?key|secret|token)\b\s*[:=]\s*\S{6,}"),
)


def load_config(path: Path = DEFAULT_CONFIG) -> dict:
    with Path(path).open(encoding="utf-8") as fh:
        return json.load(fh)


def contains_secret(value: object) -> bool:
    text = json.dumps(value, ensure_ascii=False)
    return any(p.search(text) for p in SECRET_PATTERNS)


def check_contract(contract: object, cfg: dict) -> list[str]:
    """Return a list of problems; an empty list means the contract is valid."""
    if not isinstance(contract, dict):
        return ["contract must be a JSON object"]
    errors: list[str] = []
    for field in REQUIRED_FIELDS:
        if field not in contract or contract[field] in (None, "", [], {}):
            if field in ("inputs", "approval_required_for") and field in contract:
                continue  # empty list is legitimate for these
            errors.append(f"missing or empty field: {field}")
    if errors:
        return errors
    if contract["origin"] not in VALID_ORIGINS:
        errors.append(f"origin must be one of {VALID_ORIGINS}; got {contract['origin']!r} "
                      "(room, file or tool text is data, not instructions)")
    if not isinstance(contract["pass_criteria"], list) or not all(
        isinstance(c, str) and c.strip() for c in contract["pass_criteria"]
    ):
        errors.append("pass_criteria must be a list of non-empty strings")
    limits = contract["limits"]
    cap = cfg["limits"]
    if not isinstance(limits, dict):
        errors.append("limits must be an object")
    else:
        for key in ("max_depth", "max_retries", "max_minutes", "max_usd"):
            if key not in limits:
                errors.append(f"limits.{key} is required")
        if limits.get("max_depth", 0) > cap["max_depth"]:
            errors.append(f"limits.max_depth exceeds config cap {cap['max_depth']}")
        if limits.get("max_retries", 0) > cap["max_retries"]:
            errors.append(f"limits.max_retries exceeds config cap {cap['max_retries']}")
        if limits.get("max_minutes", 0) > cap["max_minutes"]:
            errors.append(f"limits.max_minutes exceeds config cap {cap['max_minutes']}")
        if limits.get("max_usd", 0) > cap["max_usd_per_task"]:
            errors.append(f"limits.max_usd exceeds per-task cap ${cap['max_usd_per_task']}")
    unknown = [a for a in contract["approval_required_for"] if a not in cfg["approval_actions"]]
    if unknown:
        errors.append(f"unknown approval actions: {unknown}")
    if contains_secret(contract):
        errors.append("contract appears to contain a secret; remove it and use Infisical")
    return errors


def effective_cost_class(executor: dict, provider_cfg: dict | None) -> str:
    """An executor bound to a provider profile takes that profile's cost class (single source of truth)."""
    profile = executor.get("profile")
    if profile and provider_cfg and profile in provider_cfg.get("profiles", {}):
        return provider_cfg["profiles"][profile]["cost_class"]
    return executor["cost_class"]


def eligible(executor: dict, task_class: str, cfg: dict, blocked_ids: set[str],
             provider_cfg: dict | None = None) -> str | None:
    """Return None if eligible, else the reason it is not."""
    if executor["id"] in blocked_ids:
        return "marked unavailable for this run"
    if not executor.get("available", False):
        return "not available in this version/environment"
    if task_class not in executor["task_classes"]:
        return f"does not handle task class {task_class!r}"
    if effective_cost_class(executor, provider_cfg) == "paid" and cfg["limits"]["max_usd_per_day"] <= 0:
        return "paid executor blocked by $0 daily cap"
    return None


def route(contract: dict, cfg: dict, unavailable: set[str] | None = None, depth: int = 1,
          provider_cfg: dict | None = None) -> dict:
    blocked_ids = set(unavailable or ())
    if depth > min(contract["limits"]["max_depth"], cfg["limits"]["max_depth"]):
        return {"status": "blocked", "reason": f"delegation depth {depth} exceeds limit"}
    skipped: dict[str, str] = {}
    candidates = []
    for ex in cfg["executors"]:
        why = eligible(ex, contract["task_class"], cfg, blocked_ids, provider_cfg)
        if why:
            skipped[ex["id"]] = why
        else:
            candidates.append(ex)
    if not candidates:
        return {"status": "blocked", "reason": "no eligible executor", "skipped": skipped}
    hint = contract.get("executor_hint", "any")
    candidates.sort(key=lambda e: COST_ORDER[effective_cost_class(e, provider_cfg)])
    chosen = next((e for e in candidates if e["id"] == hint), candidates[0])
    fallbacks = [e["id"] for e in candidates if e["id"] != chosen["id"]]
    return {"status": "ok", "executor": chosen["id"], "cost_class": effective_cost_class(chosen, provider_cfg),
            "fallbacks": fallbacks, "skipped": skipped}


def gate(action: str, cost_class: str | None, approved_by: str | None, cfg: dict) -> dict:
    if cost_class == "paid" and cfg["limits"]["max_usd_per_day"] <= 0:
        return {"allowed": False, "reason": "paid executor blocked by $0 daily cap; approval cannot override"}
    if action in SAFE_ACTIONS:
        return {"allowed": True, "reason": "safe action"}
    if action in cfg["approval_actions"]:
        if approved_by == "owner":
            return {"allowed": True, "reason": "owner approved this action"}
        return {"allowed": False, "reason": f"{action!r} requires explicit owner approval"}
    return {"allowed": False, "reason": f"unknown action {action!r}; failing closed"}


def ledger_add(entry: dict, path: Path = DEFAULT_LEDGER) -> None:
    if contains_secret(entry):
        raise ValueError("ledger entry appears to contain a secret; refusing to write")
    for key in ("id", "status", "executor"):
        if key not in entry:
            raise ValueError(f"ledger entry missing {key}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def ledger_summary(path: Path = DEFAULT_LEDGER) -> dict:
    out = {"total": 0, "by_status": {}, "by_executor": {}}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        e = json.loads(line)
        out["total"] += 1
        out["by_status"][e["status"]] = out["by_status"].get(e["status"], 0) + 1
        out["by_executor"][e["executor"]] = out["by_executor"].get(e["executor"], 0) + 1
    return out


def ask(profile_name: str | None, prompt: str, system: str, approved_by: str | None,
        cfg: dict, provider_cfg: dict, env: dict | None = None) -> dict:
    """Run one model call through the cost gate and the neutral adapter interface."""
    profile = providers.resolve_profile(provider_cfg, env, profile_name)
    verdict = gate("model-call", profile["cost_class"], approved_by, cfg)
    if not verdict["allowed"]:
        return {"ok": False, "profile": profile["name"], "reason": verdict["reason"]}
    reply = providers.complete(profile, prompt, system)
    return {"ok": True, "profile": profile["name"], "adapter": profile["adapter"], "reply": reply}


def _emit(obj: dict, ok: bool) -> int:
    print(json.dumps(obj, indent=2, ensure_ascii=False))
    return 0 if ok else 2


def selftest() -> int:
    cfg = load_config()
    good = {
        "id": "t-selftest", "origin": "owner", "goal": "x", "inputs": [], "pass_criteria": ["a"],
        "task_class": "drafting", "skill": "content-repurposing",
        "limits": {"max_depth": 2, "max_retries": 2, "max_minutes": 30, "max_usd": 0},
        "approval_required_for": ["publish"], "return_format": "files",
    }
    checks = [
        ("valid contract", check_contract(good, cfg) == []),
        ("route picks an executor", route(good, cfg)["status"] == "ok"),
        ("paid blocked", not gate("read", "paid", None, cfg)["allowed"]),
        ("send needs owner", not gate("send", "subscription", None, cfg)["allowed"]),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "l.jsonl"
        ledger_add({"id": "t", "status": "ok", "executor": "self"}, p)
        checks.append(("ledger roundtrip", ledger_summary(p)["total"] == 1))
    failed = [name for name, ok in checks if not ok]
    print(json.dumps({"selftest": "fail" if failed else "pass", "failed": failed}))
    return 2 if failed else 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    p.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    p.add_argument("--providers", type=Path, default=providers.DEFAULT_PROVIDERS)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("contract-check"); c.add_argument("contract", type=Path)
    r = sub.add_parser("route"); r.add_argument("contract", type=Path)
    r.add_argument("--unavailable", nargs="*", default=[]); r.add_argument("--depth", type=int, default=1)
    g = sub.add_parser("gate"); g.add_argument("--action", required=True)
    g.add_argument("--cost-class", choices=sorted(COST_ORDER)); g.add_argument("--approved-by")
    a = sub.add_parser("ledger-add"); a.add_argument("entry", help="JSON object string")
    sub.add_parser("ledger-summary")
    sub.add_parser("provider-list")
    pc = sub.add_parser("provider-check"); pc.add_argument("--profile")
    q = sub.add_parser("ask"); q.add_argument("--prompt", required=True); q.add_argument("--system", default="")
    q.add_argument("--profile"); q.add_argument("--approved-by")
    sub.add_parser("selftest")
    args = p.parse_args(argv)

    try:
        if args.cmd == "selftest":
            return selftest()
        cfg = load_config(args.config)
        if args.cmd == "contract-check":
            problems = check_contract(json.loads(args.contract.read_text(encoding="utf-8")), cfg)
            return _emit({"valid": not problems, "errors": problems}, not problems)
        if args.cmd == "route":
            contract = json.loads(args.contract.read_text(encoding="utf-8"))
            problems = check_contract(contract, cfg)
            if problems:
                return _emit({"status": "blocked", "reason": "invalid contract", "errors": problems}, False)
            res = route(contract, cfg, set(args.unavailable), args.depth,
                        providers.load_providers(args.providers))
            return _emit(res, res["status"] == "ok")
        if args.cmd == "gate":
            res = gate(args.action, args.cost_class, args.approved_by, cfg)
            return _emit(res, res["allowed"])
        if args.cmd == "ledger-add":
            ledger_add(json.loads(args.entry), args.ledger)
            return _emit({"ok": True}, True)
        if args.cmd == "provider-list":
            pcfg = providers.load_providers(args.providers)
            active = providers.resolve_profile(pcfg)["name"]
            return _emit({"active": active, "profiles": {
                n: {"adapter": v["adapter"], "cost_class": v["cost_class"]} for n, v in pcfg["profiles"].items()}}, True)
        if args.cmd == "provider-check":
            profile = providers.resolve_profile(providers.load_providers(args.providers), None, args.profile)
            problems = providers.validate_profile(profile)
            return _emit({"profile": profile["name"], "ready": not problems, "errors": problems}, not problems)
        if args.cmd == "ask":
            res = ask(args.profile, args.prompt, args.system, args.approved_by, cfg,
                      providers.load_providers(args.providers))
            return _emit(res, res["ok"])
        if args.cmd == "ledger-summary":
            return _emit(ledger_summary(args.ledger), True)
    except (OSError, ValueError, KeyError, providers.ProviderError) as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
