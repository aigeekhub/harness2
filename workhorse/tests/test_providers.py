"""Provider-neutrality tests. Expected results written first:
the same code must reach different backends by config/env alone, paid stays blocked at $0,
and no provider name may appear in prompts, skills, code, or shipped config."""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import providers as pv  # noqa: E402
import workhorse as wh  # noqa: E402

CFG = wh.load_config()
PCFG = pv.load_providers(overlay=False)  # hermetic: ignore any machine-local overlay


class _Handler(BaseHTTPRequestHandler):
    seen: list[dict] = []

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).seen.append({"path": self.path, "auth": self.headers.get("Authorization"),
                                "x-key": self.headers.get("x-key"), "body": body})
        if self.path.endswith("/chat/completions"):
            out = {"choices": [{"message": {"content": "reply-from-A"}}]}
        elif self.path.endswith("/messages"):
            out = {"content": [{"type": "text", "text": "reply-from-B"}]}
        else:
            self.send_error(404)
            return
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: object) -> None:  # silence
        pass


class SwapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = HTTPServer(("127.0.0.1", 0), _Handler)
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/v1"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()

    def setUp(self) -> None:
        _Handler.seen.clear()
        self.cfg = json.loads(json.dumps(PCFG))
        self.cfg["profiles"]["api-a"].update(base_url=self.url, model="m-a", cost_class="free")
        self.cfg["profiles"]["api-b"].update(base_url=self.url, model="m-b", cost_class="subscription",
                                             extra_headers={"x-note": "1"})
        self.cfg["profiles"]["api-b"]["auth_header"] = "x-key"

    def ask(self, env: dict, **kw: object) -> dict:
        with mock.patch.dict(os.environ, env, clear=False):
            return wh.ask(None, "ping", "sys", None, CFG, self.cfg, env={**os.environ})

    def test_default_is_offline_dry_run(self) -> None:
        res = self.ask({})
        self.assertEqual((res["profile"], res["adapter"]), ("dry-run", "mock"))

    def test_swap_chat_completions_by_env_only(self) -> None:
        res = self.ask({"WORKHORSE_PROVIDER": "api-a", "WORKHORSE_API_KEY_A": "k-a"})
        self.assertEqual(res["reply"], "reply-from-A")
        seen = _Handler.seen[-1]
        self.assertEqual(seen["auth"], "Bearer k-a")
        self.assertEqual(seen["body"]["model"], "m-a")
        self.assertEqual(seen["body"]["messages"][0]["role"], "system")

    def test_swap_messages_api_by_env_only(self) -> None:
        res = self.ask({"WORKHORSE_PROVIDER": "api-b", "WORKHORSE_API_KEY_B": "k-b"})
        self.assertEqual(res["reply"], "reply-from-B")
        seen = _Handler.seen[-1]
        self.assertEqual(seen["x-key"], "k-b")
        self.assertEqual(seen["body"]["system"], "sys")

    def test_model_and_endpoint_override_by_env(self) -> None:
        self.ask({"WORKHORSE_PROVIDER": "api-a", "WORKHORSE_API_KEY_A": "k",
                  "WORKHORSE_MODEL": "other-model"})
        self.assertEqual(_Handler.seen[-1]["body"]["model"], "other-model")

    def test_command_adapter_swaps_to_any_cli(self) -> None:
        self.cfg["profiles"]["cli-agent"].update(
            command=[sys.executable, "-c", "import sys;print('cli:'+sys.argv[1]+':'+sys.stdin.read().strip()[-4:])", "{model}"],
            model="m-cli")
        res = self.ask({"WORKHORSE_PROVIDER": "cli-agent"})
        self.assertEqual(res["reply"], "cli:m-cli:ping")

    def test_command_adapter_system_slot(self) -> None:
        self.cfg["profiles"]["cli-agent"].update(
            command=[sys.executable, "-c", "import sys;print('sys='+sys.argv[1]+' in='+sys.stdin.read().strip())", "{system}"],
            model="m")
        res = self.ask({"WORKHORSE_PROVIDER": "cli-agent"})
        self.assertEqual(res["reply"], "sys=sys in=ping")

    def test_same_function_different_backends(self) -> None:
        a = self.ask({"WORKHORSE_PROVIDER": "api-a", "WORKHORSE_API_KEY_A": "k"})["reply"]
        b = self.ask({"WORKHORSE_PROVIDER": "api-b", "WORKHORSE_API_KEY_B": "k"})["reply"]
        self.assertNotEqual(a, b)


class CapAndConfigTests(unittest.TestCase):
    def test_paid_profile_blocked_at_zero_cap(self) -> None:
        res = wh.ask("api-a", "x", "", "owner", CFG, PCFG, env={})
        self.assertFalse(res["ok"])
        self.assertIn("$0", res["reason"])

    def test_misdeclared_paid_is_the_owners_responsibility_but_placeholders_still_fail(self) -> None:
        cfg = json.loads(json.dumps(PCFG))
        cfg["profiles"]["api-a"]["cost_class"] = "free"
        with self.assertRaises(pv.ProviderError):
            wh.ask("api-a", "x", "", None, CFG, cfg, env={"WORKHORSE_API_KEY_A": "k"})

    def test_unknown_profile_rejected(self) -> None:
        with self.assertRaises(pv.ProviderError):
            pv.resolve_profile(PCFG, {}, "nope")

    def test_missing_key_env_reported_without_leaking(self) -> None:
        profile = {**PCFG["profiles"]["api-a"], "base_url": "http://127.0.0.1:1/v1", "model": "m"}
        errs = pv.validate_profile(profile, env={})
        self.assertTrue(any("WORKHORSE_API_KEY_A" in e for e in errs))

    def test_routing_uses_profile_cost_class(self) -> None:
        cfg = json.loads(json.dumps(CFG))
        for ex in cfg["executors"]:
            if ex["id"] == "paid-api-worker":
                ex["available"] = True
                ex["cost_class"] = "free"  # lie in routing; profile says paid
        contract = json.loads((ROOT / "examples" / "contract_repurpose.json").read_text(encoding="utf-8"))
        res = wh.route(contract, cfg, provider_cfg=PCFG)
        self.assertIn("$0", res["skipped"]["paid-api-worker"])

    def test_every_profile_declares_valid_adapter_and_cost_class(self) -> None:
        for name, prof in PCFG["profiles"].items():
            self.assertIn(prof["adapter"], pv.ADAPTERS, name)
            self.assertIn(prof["cost_class"], pv.COST_CLASSES, name)

    def test_no_secret_values_in_provider_config(self) -> None:
        self.assertFalse(wh.contains_secret(PCFG))


DENYLIST = re.compile(
    r"openai|anthropic|claude|gemini|gpt|grok|openrouter|codex|ollama|mistral|llama|qwen|"
    r"deepseek|\bmuse\b|vertex|bedrock|cohere|\bxai\b", re.I)


class OverlayTests(unittest.TestCase):
    def test_local_overlay_adds_profile_and_default(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "providers.json"
            base.write_text(json.dumps({"default": "a", "profiles": {"a": {"adapter": "mock", "cost_class": "free"}}}))
            (Path(tmp) / "providers.local.json").write_text(json.dumps(
                {"default": "b", "profiles": {"b": {"adapter": "mock", "cost_class": "subscription"}}}))
            merged = pv.load_providers(base)
            self.assertEqual(sorted(merged["profiles"]), ["a", "b"])
            self.assertEqual(merged["default"], "b")
            self.assertEqual(pv.load_providers(base, overlay=False)["default"], "a")

    def test_local_overlay_is_gitignored(self) -> None:
        self.assertIn("providers.local.json", (ROOT / ".gitignore").read_text(encoding="utf-8"))


class NoHardcodedProviderTests(unittest.TestCase):
    def test_no_provider_names_in_prompts_skills_code_or_config(self) -> None:
        targets = [ROOT / "AGENTS.md", *sorted((ROOT / "skills").rglob("*.md")),
                   *sorted((ROOT / "tools").glob("*.py")), *sorted(f for f in (ROOT / "config").glob("*.json") if not f.name.endswith(".local.json")),
                   *sorted((ROOT / "examples").glob("*"))]
        hits = [f"{f.relative_to(ROOT)}: {m.group(0)}" for f in targets
                for m in DENYLIST.finditer(f.read_text(encoding="utf-8"))]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
