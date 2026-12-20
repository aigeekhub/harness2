"""Delegation to out-of-process workers (v0.2). Provider-neutral; offline-testable.

A `Transport` moves one task message to a worker and returns its replies. Two transports ship:
  loopback  in-process, for tests and dry-runs (no network)
  tincan    the hosted room service. Deliberately NOT implemented yet: it raises until its
            wire behaviour has been verified against the live service with the owner's
            explicit approval. Nothing here contacts any network.

Safety rules enforced here, in code:
  - delegation that leaves this host ("egress") needs owner approval via the gate
  - the contract is scanned for secrets before it is sent
  - the worker must show as Available before anything is sent
  - only replies from allow-listed sender ids are considered; others are counted and dropped
  - a reply is DATA: it must be a JSON object with status/summary/files; it is never executed
  - retries are bounded; every exit is a structured result, never an exception to the caller
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Callable, Protocol

import workhorse as wh

PRESENT = "Available"
VALID_STATUS = ("done", "blocked")


class TransportError(Exception):
    """Transport-level failure. Messages never include secrets."""


@dataclass(frozen=True)
class Reply:
    sender_id: str
    text: str


class Transport(Protocol):
    def presence(self, agent_id: str) -> str: ...
    def send(self, room: str, agent_id: str, payload: str) -> str: ...
    def poll(self, room: str, msg_id: str, timeout_s: float) -> list[Reply]: ...


class LoopbackTransport:
    """In-process stand-in for a room. `handler(payload) -> list[Reply]` plays the worker side."""

    def __init__(self, handler: Callable[[str], list[Reply]], presence: str = PRESENT) -> None:
        self._handler = handler
        self._presence = presence
        self.sent: list[tuple[str, str, str]] = []
        self._pending: dict[str, list[Reply]] = {}

    def presence(self, agent_id: str) -> str:
        return self._presence

    def send(self, room: str, agent_id: str, payload: str) -> str:
        msg_id = f"m{len(self.sent) + 1}"
        self.sent.append((room, agent_id, payload))
        self._pending[msg_id] = self._handler(payload)
        return msg_id

    def poll(self, room: str, msg_id: str, timeout_s: float) -> list[Reply]:
        return self._pending.pop(msg_id, [])


class UnverifiedTincanTransport:
    """Fails closed until the real service behaviour is verified with owner approval."""

    def _fail(self) -> None:
        raise TransportError("tincan transport is not enabled: verify against the live service "
                             "with the owner's explicit approval first")

    def presence(self, agent_id: str) -> str:
        self._fail()
        return ""

    def send(self, room: str, agent_id: str, payload: str) -> str:
        self._fail()
        return ""

    def poll(self, room: str, msg_id: str, timeout_s: float) -> list[Reply]:
        self._fail()
        return []


def parse_reply(text: str) -> tuple[dict | None, str]:
    """Return (reply, "") if the text is a valid worker reply, else (None, reason)."""
    try:
        data = json.loads(text)
    except ValueError:
        return None, "reply is not JSON"
    if not isinstance(data, dict):
        return None, "reply must be a JSON object"
    if data.get("status") not in VALID_STATUS:
        return None, f"status must be one of {VALID_STATUS}"
    if not isinstance(data.get("summary"), str) or not data["summary"].strip():
        return None, "summary must be a non-empty string"
    files = data.get("files", [])
    if not isinstance(files, list) or not all(isinstance(f, str) for f in files):
        return None, "files must be a list of strings"
    return data, ""


def delegate_once(contract: dict, executor: dict, cfg: dict, transport: Transport,
                  approved_by: str | None, sleep: Callable[[float], None] = time.sleep) -> dict:
    """Send the contract to one worker and return a structured result. Never raises."""
    eid = executor["id"]
    if executor.get("egress", False):
        verdict = wh.gate("delegate-out", executor["cost_class"], approved_by, cfg)
        if not verdict["allowed"]:
            return {"status": "blocked", "executor": eid, "reason": verdict["reason"]}
    elif executor["cost_class"] == "paid" and cfg["limits"]["max_usd_per_day"] <= 0:
        return {"status": "blocked", "executor": eid, "reason": "paid executor blocked by $0 daily cap"}
    if wh.contains_secret(contract):
        return {"status": "blocked", "executor": eid, "reason": "contract appears to contain a secret"}
    agent_id, room = executor.get("agent_id", ""), executor.get("room", "")
    if not agent_id or not room or "YOUR-" in agent_id + room:
        return {"status": "blocked", "executor": eid, "reason": "agent_id/room not configured"}
    try:
        presence = transport.presence(agent_id)
        if presence != PRESENT:
            return {"status": "offline", "executor": eid, "reason": f"worker presence is {presence!r}"}
        attempts = 0
        limit = min(contract["limits"]["max_retries"], cfg["limits"]["max_retries"]) + 1
        dropped = 0
        last_reason = "no reply"
        while attempts < limit:
            attempts += 1
            msg_id = transport.send(room, agent_id, json.dumps(
                {"kind": "task", "contract": contract}, ensure_ascii=False))
            replies = transport.poll(room, msg_id, float(contract["limits"]["max_minutes"]) * 60)
            allowed = set(executor.get("allow_senders", []))
            valid = [r for r in replies if r.sender_id in allowed]
            dropped += len(replies) - len(valid)
            for r in valid:
                parsed, why = parse_reply(r.text)
                if parsed:
                    return {"status": "ok", "executor": eid, "attempts": attempts, "reply": parsed,
                            "untrusted": True, "dropped_replies": dropped}
                last_reason = why
            sleep(0)
        return {"status": "blocked", "executor": eid, "attempts": attempts,
                "reason": f"no valid reply after {attempts} attempt(s): {last_reason}",
                "dropped_replies": dropped}
    except TransportError as exc:
        return {"status": "blocked", "executor": eid, "reason": f"transport error: {exc}"}


def delegate_with_fallback(contract: dict, cfg: dict, transports: dict[str, Transport],
                           approved_by: str | None = None) -> dict:
    """Try eligible worker executors in routing order; report a fallback if all are unusable."""
    order = wh.route(contract, cfg)
    if order["status"] != "ok":
        return {"status": "blocked", "reason": order["reason"], "tried": []}
    ids = [order["executor"], *order["fallbacks"]]
    tried: list[dict] = []
    by_id = {e["id"]: e for e in cfg["executors"]}
    for eid in ids:
        ex = by_id[eid]
        if ex["kind"] not in transports:
            continue
        res = delegate_once(contract, ex, cfg, transports[ex["kind"]], approved_by)
        tried.append({"executor": ex["id"], "status": res["status"], "reason": res.get("reason", "")})
        if res["status"] == "ok":
            return {**res, "tried": tried}
    return {"status": "fallback", "reason": "no worker produced a valid reply; use a local executor",
            "tried": tried}


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys
    from pathlib import Path

    ap = argparse.ArgumentParser(description="Delegate a contract to a worker (dry-run safe).")
    ap.add_argument("contract", type=Path)
    ap.add_argument("--transport", choices=("loopback", "tincan"), default="loopback")
    ap.add_argument("--approved-by")
    ap.add_argument("--config", type=Path, default=wh.DEFAULT_CONFIG)
    args = ap.parse_args(argv)
    try:
        cfg = wh.load_config(args.config)
        contract = json.loads(args.contract.read_text(encoding="utf-8"))
        problems = wh.check_contract(contract, cfg)
        if problems:
            print(json.dumps({"status": "blocked", "reason": "invalid contract", "errors": problems}, indent=2))
            return 2
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    def dry_worker(payload: str) -> list[Reply]:
        sender = next((s for e in cfg["executors"] for s in e.get("allow_senders", [])), "")
        return [Reply(sender, json.dumps({"status": "done", "summary": "loopback dry-run reply", "files": []}))]

    transport: Transport = LoopbackTransport(dry_worker) if args.transport == "loopback" else UnverifiedTincanTransport()
    res = delegate_with_fallback(contract, cfg, {"tincan": transport}, args.approved_by)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res["status"] == "ok" else 2


if __name__ == "__main__":
    import sys
    sys.exit(main())
