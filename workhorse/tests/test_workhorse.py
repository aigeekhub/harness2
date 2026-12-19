"""Expected results were written before the tool was run. Cases map to design doc cases 2-8."""

from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import workhorse as wh  # noqa: E402

CFG = wh.load_config()
GOOD = json.loads((ROOT / "examples" / "contract_repurpose.json").read_text(encoding="utf-8"))


def contract(**overrides: object) -> dict:
    c = copy.deepcopy(GOOD)
    c.update(overrides)
    return c


class ContractTests(unittest.TestCase):
    def test_example_contract_is_valid(self) -> None:
        self.assertEqual(wh.check_contract(GOOD, CFG), [])

    def test_missing_pass_criteria_rejected(self) -> None:  # case 2: missing input
        c = contract()
        del c["pass_criteria"]
        self.assertTrue(any("pass_criteria" in e for e in wh.check_contract(c, CFG)))

    def test_empty_pass_criteria_rejected(self) -> None:
        self.assertTrue(wh.check_contract(contract(pass_criteria=[]), CFG))

    def test_room_origin_rejected(self) -> None:  # case 5: injection from non-owner source
        errs = wh.check_contract(contract(origin="room"), CFG)
        self.assertTrue(any("origin" in e for e in errs))

    def test_secret_in_contract_rejected(self) -> None:
        errs = wh.check_contract(contract(goal="use api_key = abcd1234efgh5678"), CFG)
        self.assertTrue(any("secret" in e for e in errs))

    def test_budget_above_cap_rejected(self) -> None:  # case 7: budget breach
        limits = dict(GOOD["limits"], max_usd=5)
        self.assertTrue(any("max_usd" in e for e in wh.check_contract(contract(limits=limits), CFG)))

    def test_depth_above_cap_rejected(self) -> None:
        limits = dict(GOOD["limits"], max_depth=5)
        self.assertTrue(any("max_depth" in e for e in wh.check_contract(contract(limits=limits), CFG)))

    def test_non_object_rejected(self) -> None:
        self.assertEqual(wh.check_contract([], CFG), ["contract must be a JSON object"])


class RouteTests(unittest.TestCase):
    def test_routes_to_available_non_paid(self) -> None:
        res = wh.route(GOOD, CFG)
        self.assertEqual(res["status"], "ok")
        self.assertNotEqual(res["cost_class"], "paid")

    def test_falls_back_when_executor_unavailable(self) -> None:  # case 3: worker offline
        first = wh.route(GOOD, CFG)["executor"]
        res = wh.route(GOOD, CFG, unavailable={first})
        self.assertEqual(res["status"], "ok")
        self.assertNotEqual(res["executor"], first)
        self.assertIn(first, res["skipped"])

    def test_blocked_when_nothing_eligible(self) -> None:
        res = wh.route(contract(task_class="code"), CFG)  # tincan-codex is v0.2, unavailable
        self.assertEqual(res["status"], "blocked")

    def test_paid_executor_never_chosen_under_zero_cap(self) -> None:
        cfg = copy.deepcopy(CFG)
        for ex in cfg["executors"]:
            if ex["id"] == "paid-api-worker":
                ex["available"] = True
        res = wh.route(GOOD, cfg)
        self.assertNotEqual(res.get("executor"), "paid-api-worker")
        self.assertIn("$0", res["skipped"]["paid-api-worker"])

    def test_depth_limit_blocks(self) -> None:
        self.assertEqual(wh.route(GOOD, CFG, depth=3)["status"], "blocked")

    def test_hint_honored_when_eligible(self) -> None:
        res = wh.route(contract(executor_hint="local-subagent"), CFG)
        self.assertEqual(res["executor"], "local-subagent")


class GateTests(unittest.TestCase):
    def test_send_blocked_without_approval(self) -> None:  # case 6
        self.assertFalse(wh.gate("send", "subscription", None, CFG)["allowed"])

    def test_send_allowed_with_owner_approval(self) -> None:
        self.assertTrue(wh.gate("send", "subscription", "owner", CFG)["allowed"])

    def test_worker_cannot_approve(self) -> None:
        self.assertFalse(wh.gate("publish", "subscription", "worker-agent", CFG)["allowed"])

    def test_paid_blocked_even_with_approval(self) -> None:  # case 7
        self.assertFalse(wh.gate("draft", "paid", "owner", CFG)["allowed"])

    def test_draft_allowed(self) -> None:
        self.assertTrue(wh.gate("draft", "subscription", None, CFG)["allowed"])

    def test_unknown_action_fails_closed(self) -> None:
        self.assertFalse(wh.gate("wire-money", "free", "owner", CFG)["allowed"])

    def test_nonzero_cap_allows_paid(self) -> None:
        cfg = copy.deepcopy(CFG)
        cfg["limits"]["max_usd_per_day"] = 5
        self.assertTrue(wh.gate("draft", "paid", None, cfg)["allowed"])


class LedgerTests(unittest.TestCase):
    def test_roundtrip_and_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "l.jsonl"
            wh.ledger_add({"id": "a", "status": "ok", "executor": "self"}, p)
            wh.ledger_add({"id": "b", "status": "blocked", "executor": "self"}, p)
            s = wh.ledger_summary(p)
            self.assertEqual(s["total"], 2)
            self.assertEqual(s["by_status"], {"ok": 1, "blocked": 1})

    def test_secret_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                wh.ledger_add({"id": "a", "status": "ok", "executor": "self",
                               "note": "token=abcdef123456"}, Path(tmp) / "l.jsonl")

    def test_missing_field_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                wh.ledger_add({"id": "a"}, Path(tmp) / "l.jsonl")


class SkillTests(unittest.TestCase):
    def test_every_skill_has_frontmatter_and_matching_name(self) -> None:
        skills = sorted((ROOT / "skills").iterdir())
        self.assertEqual(len(skills), 6)
        for d in skills:
            text = (d / "SKILL.md").read_text(encoding="utf-8")
            self.assertTrue(text.startswith("---\n"), d.name)
            self.assertIn(f"name: {d.name}\n", text)
            self.assertIn("description:", text)

    def test_side_effect_skills_state_hard_stops(self) -> None:
        for name in ("lead-getter", "content-repurposing"):
            text = (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("Hard stops", text)


if __name__ == "__main__":
    unittest.main()
