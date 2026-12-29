"""Offline tests for the VPS maintainer. No network, no real server, no real model."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import vps  # noqa: E402
import workhorse as wh  # noqa: E402

CFG = wh.load_config()
VCFG = vps.load_config()
GOOD = "\n".join(f"{h}\nbody" for h in vps.REPORT_HEADINGS)


def mock_provider(reply: str = GOOD, cost: str = "free") -> dict:
    return {"default": "m", "profiles": {"m": {"adapter": "command", "command": [sys.executable, "-c", f"print({reply!r})"], "cost_class": cost}}}


def fake_ssh(script: str, cfg: dict) -> str:
    out = []
    for n in cfg["probes"]:
        if f"echo '=== {n} ==='" in script:
            body = "sudo: a password is required" if cfg["probes"][n].get("needs_sudo") else f"{n} output password=hunter2hunter2"
            out.append(f"=== {n} ===\n{body}\n")
    return "\n".join(out)


class ProbeAllowListTests(unittest.TestCase):
    def test_every_shipped_probe_passes(self) -> None:
        for n, p in VCFG["probes"].items():
            self.assertEqual(vps.validate_probe(n, p), [], n)

    def test_dangerous_probes_are_rejected(self) -> None:
        bad = ["rm -rf /tmp/x", "echo hi > /etc/motd", "cat /etc/shadow", "ls | tee f", "systemctl restart cloudroom",
               "apt-get upgrade -y", "ufw disable", "reboot", "cat ~/.ssh/id_x", "echo $(id)", "git pull", "kill 1"]
        for cmd in bad:
            self.assertTrue(vps.validate_probe("x", {"cmd": cmd}), cmd)

    def test_sudo_only_for_listed_read_commands(self) -> None:
        self.assertTrue(vps.validate_probe("x", {"cmd": "sudo -n systemctl status ssh", "needs_sudo": True}))
        self.assertTrue(vps.validate_probe("x", {"cmd": "sudo -n /usr/sbin/ufw status verbose"}))  # not marked
        self.assertEqual(vps.validate_probe("x", {"cmd": "sudo -n /usr/sbin/ufw status verbose", "needs_sudo": True}), [])
        self.assertTrue(vps.validate_probe("x", {"cmd": "sudo -n /usr/sbin/ufw status verbose extra", "needs_sudo": True}))

    def test_load_config_refuses_a_bad_probe(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "v.json"
            p.write_text(json.dumps({**VCFG, "probes": {**VCFG["probes"], "evil": {"about": "x", "cmd": "rm -rf /"}}}))
            with self.assertRaises(vps.VpsError):
                vps.load_config(p)

    def test_sudoers_example_matches_probes(self) -> None:
        text = (ROOT / "config" / "vps-sudoers.example").read_text(encoding="utf-8")
        for p in VCFG["probes"].values():
            if p.get("needs_sudo"):
                self.assertIn(p["cmd"].replace("sudo -n ", ""), text)
        for banned in ("ALL=(ALL)", "systemctl", "apt", "bash", "*"):
            self.assertNotIn(banned, "\n".join(l for l in text.splitlines() if not l.startswith("#")))


class SelectionTests(unittest.TestCase):
    def test_defaults_plus_keywords(self) -> None:
        names = vps.select_probes("why does the agent sandbox fail?", VCFG)
        self.assertTrue(set(VCFG["default_probes"]) <= set(names))
        self.assertIn("agent-sandbox", names)
        self.assertNotIn("firewall", names)

    def test_explicit_and_unknown(self) -> None:
        self.assertEqual(vps.select_probes("", VCFG, ["disk"]), ["disk"])
        with self.assertRaises(vps.VpsError):
            vps.select_probes("", VCFG, ["nope"])


class SnapshotTests(unittest.TestCase):
    def test_parse_marks_skipped_and_redacts(self) -> None:
        snap = vps.parse_snapshot(fake_ssh(vps.build_script(["disk", "firewall"], VCFG), VCFG), ["disk", "firewall", "memory"])
        self.assertEqual(snap["firewall"]["status"], "skipped")
        self.assertEqual(snap["memory"]["status"], "missing")
        self.assertNotIn("hunter2", snap["disk"]["text"])
        self.assertIn("[REDACTED]", snap["disk"]["text"])

    def test_script_has_timeout_and_cap(self) -> None:
        s = vps.build_script(["disk"], VCFG)
        self.assertIn("timeout 20", s)
        self.assertIn("head -c 12000", s)


class AskTests(unittest.TestCase):
    def run_ask(self, request="is it healthy?", provider=None, runner=fake_ssh):
        d = Path(tempfile.mkdtemp())
        return vps.ask(request, d / "o", d / "ledger.jsonl", CFG, VCFG, provider or mock_provider(), None, runner), d

    def test_report_saved_and_ledgered(self) -> None:
        (path, reply), d = self.run_ask()
        self.assertTrue(path.is_file())
        self.assertTrue((path.parent / "snapshot.txt").is_file())
        self.assertNotIn("hunter2", (path.parent / "snapshot.txt").read_text())
        line = json.loads((d / "ledger.jsonl").read_text().splitlines()[-1])
        self.assertEqual(line["status"], "reported")
        self.assertFalse(line["verified"])

    def test_format_failure_is_flagged_after_bounded_retries(self) -> None:
        (_, reply), _ = self.run_ask(provider=mock_provider("just chatting"))
        self.assertIn("Format check failed", reply)

    def test_paid_profile_blocked(self) -> None:
        with self.assertRaises(vps.VpsError):
            self.run_ask(provider=mock_provider(cost="paid"))

    def test_ssh_failure_stops_and_logs(self) -> None:
        def down(script, cfg):
            raise vps.VpsError("could not reach the server over SSH: timeout")
        d = Path(tempfile.mkdtemp())
        with self.assertRaises(vps.VpsError):
            vps.ask("hi", d / "o", d / "l.jsonl", CFG, VCFG, mock_provider(), None, down)
        self.assertEqual(json.loads((d / "l.jsonl").read_text())["status"], "failed")

    def test_empty_secret_and_long_requests_refused(self) -> None:
        for bad in ("", "my password: hunter2hunter2", "x" * 2001):
            with self.assertRaises(vps.VpsError):
                self.run_ask(bad)

    def test_model_text_is_never_executed(self) -> None:
        calls = []
        def runner(script, cfg):
            calls.append(script)
            return fake_ssh(script, cfg)
        self.run_ask(provider=mock_provider(GOOD + "\n```\nrm -rf /\n```"), runner=runner)
        self.assertEqual(len(calls), 1)
        self.assertNotIn("rm -rf /", calls[0])


if __name__ == "__main__":
    unittest.main()
