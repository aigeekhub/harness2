import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import job  # noqa: E402
import workhorse as wh  # noqa: E402

MOCK = {"default": "m", "profiles": {"m": {"adapter": "mock", "cost_class": "free"}}}


class JobTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.out = self.tmp / "outputs"
        self.ledger = self.tmp / "ledger.jsonl"
        self.cfg = wh.load_config()

    def run_job(self, source, providers_cfg=MOCK):
        return job.repurpose(source, "LinkedIn", self.out, self.ledger, self.cfg, providers_cfg)

    def last_entry(self):
        return json.loads(self.ledger.read_text(encoding="utf-8").splitlines()[-1])

    def test_writes_drafts_contract_and_ledger(self):
        path, reply = self.run_job("We documented onboarding.")
        self.assertIn("We documented onboarding.", reply)
        self.assertEqual(path.read_text(encoding="utf-8").strip(), reply)
        contract = json.loads((path.parent / "contract.json").read_text(encoding="utf-8"))
        self.assertEqual(wh.check_contract(contract, self.cfg), [])
        self.assertEqual((self.last_entry()["status"], self.last_entry()["verified"]), ("drafted", False))

    def test_empty_oversized_and_secret_sources_are_refused(self):
        for bad in ("", "x" * (job.MAX_CHARS + 1), "password: hunter2222"):
            with self.assertRaises(job.JobError):
                self.run_job(bad)
        self.assertFalse(self.out.exists())

    def test_paid_profile_is_blocked(self):
        paid = {"default": "p", "profiles": {"p": {"adapter": "mock", "cost_class": "paid"}}}
        with self.assertRaises(job.JobError):
            self.run_job("hello", paid)
        self.assertFalse(self.out.exists())

    def test_failed_model_call_is_logged(self):
        broken = {"default": "c", "profiles": {"c": {
            "adapter": "command", "command": ["no-such-program-here"], "cost_class": "free"}}}
        with self.assertRaises(job.JobError):
            self.run_job("hello", broken)
        self.assertEqual(self.last_entry()["status"], "failed")

    def test_binary_file_is_refused(self):
        f = self.tmp / "a.docx"
        f.write_bytes(b"PK\x03\x04rest")
        with self.assertRaises(job.JobError):
            job.read_source(str(f))


if __name__ == "__main__":
    unittest.main()
