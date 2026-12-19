"""Provider-neutral model access for Workhorse.

One interface, four generic adapters, selected by config/env only. No vendor, product or
model name appears in this file: adapters are named for their wire format, and every
endpoint, model id, header and key variable name comes from `config/providers.json` or
`WORKHORSE_*` environment variables. Stdlib only.

Adapters
    chat_completions  POST {base_url}/chat/completions, JSON body with a `messages` list
    messages_api      POST {base_url}/messages, JSON body with `system` + `messages`
    command           run a configured argv; prompt on stdin, reply on stdout; optional
                      {model} and {system} placeholders in argv
    mock              offline echo, for dry-runs and tests
"""

from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Mapping

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROVIDERS = ROOT / "config" / "providers.json"

ENV_PROFILE = "WORKHORSE_PROVIDER"
ENV_MODEL = "WORKHORSE_MODEL"
ENV_BASE_URL = "WORKHORSE_BASE_URL"
PLACEHOLDER_MARK = "YOUR-"
COST_CLASSES = ("free", "subscription", "paid")

Message = Mapping[str, str]
Adapter = Callable[[dict, str, list[dict], int], str]


class ProviderError(Exception):
    """Configuration, transport or response problem. Never contains a secret."""


def load_providers(path: Path = DEFAULT_PROVIDERS, overlay: bool = True) -> dict:
    """Load the shipped profiles, then merge `<name>.local.json` beside it if present.

    The overlay is git-ignored and machine-specific: it is where a real endpoint, CLI or
    model for this machine lives, so the committed config stays free of provider names.
    Overlay profiles replace same-named profiles; an overlay `default` replaces the default.
    """
    path = Path(path)
    with path.open(encoding="utf-8") as fh:
        cfg = json.load(fh)
    local = path.with_name(path.stem + ".local.json")
    if overlay and local.is_file():
        with local.open(encoding="utf-8") as fh:
            extra = json.load(fh)
        cfg["profiles"] = {**cfg.get("profiles", {}), **extra.get("profiles", {})}
        if extra.get("default"):
            cfg["default"] = extra["default"]
    return cfg


def resolve_profile(cfg: dict, env: Mapping[str, str] | None = None, name: str | None = None) -> dict:
    """Pick a profile: explicit name > WORKHORSE_PROVIDER > config default. Env can override
    model and base_url. Returns a new dict; the config is not mutated."""
    env = os.environ if env is None else env
    chosen = name or env.get(ENV_PROFILE) or cfg.get("default")
    profiles = cfg.get("profiles", {})
    if not chosen or chosen not in profiles:
        raise ProviderError(f"unknown provider profile {chosen!r}; known: {sorted(profiles)}")
    profile = {**profiles[chosen], "name": chosen}
    if env.get(ENV_MODEL):
        profile["model"] = env[ENV_MODEL]
    if env.get(ENV_BASE_URL):
        profile["base_url"] = env[ENV_BASE_URL]
    return profile


def validate_profile(profile: dict, env: Mapping[str, str] | None = None) -> list[str]:
    """Static checks only; makes no network call."""
    env = os.environ if env is None else env
    errors: list[str] = []
    adapter = profile.get("adapter")
    if adapter not in ADAPTERS:
        errors.append(f"adapter must be one of {sorted(ADAPTERS)}; got {adapter!r}")
    if profile.get("cost_class") not in COST_CLASSES:
        errors.append(f"cost_class must be one of {COST_CLASSES}")
    if adapter in ("chat_completions", "messages_api"):
        base = str(profile.get("base_url", ""))
        if not base.startswith(("http://", "https://")):
            errors.append("base_url must start with http:// or https://")
        if not profile.get("model"):
            errors.append("model is required")
        key_var = profile.get("api_key_env")
        if key_var and not env.get(key_var):
            errors.append(f"environment variable {key_var} is not set (inject it with your secret manager)")
    if PLACEHOLDER_MARK in json.dumps(profile):
        errors.append("profile still contains YOUR-* placeholders; set real values in config or WORKHORSE_* env vars")
    if adapter == "command":
        cmd = profile.get("command")
        if not isinstance(cmd, list) or not cmd or not all(isinstance(a, str) for a in cmd):
            errors.append("command must be a non-empty list of strings")
    return errors


def _headers(profile: dict, env: Mapping[str, str]) -> dict[str, str]:
    headers = {"Content-Type": "application/json", **profile.get("extra_headers", {})}
    key_var = profile.get("api_key_env")
    if key_var:
        key = env.get(key_var)
        if not key:
            raise ProviderError(f"environment variable {key_var} is not set")
        headers[profile.get("auth_header", "Authorization")] = f"{profile.get('auth_scheme', 'Bearer ')}{key}"
    return headers


def _post_json(url: str, headers: dict[str, str], body: dict, timeout: int) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (scheme validated)
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise ProviderError(f"HTTP {exc.code} from provider endpoint") from None
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise ProviderError(f"transport error: {type(exc).__name__}") from None


def _chat_completions(profile: dict, system: str, messages: list[dict], timeout: int) -> str:
    env = os.environ
    body = {"model": profile["model"], "max_tokens": profile.get("max_tokens", 2048),
            "messages": ([{"role": "system", "content": system}] if system else []) + messages}
    data = _post_json(profile["base_url"].rstrip("/") + "/chat/completions", _headers(profile, env), body, timeout)
    try:
        return str(data["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError):
        raise ProviderError("unexpected response shape from chat_completions endpoint") from None


def _messages_api(profile: dict, system: str, messages: list[dict], timeout: int) -> str:
    env = os.environ
    body = {"model": profile["model"], "max_tokens": profile.get("max_tokens", 2048), "messages": messages}
    if system:
        body["system"] = system
    data = _post_json(profile["base_url"].rstrip("/") + "/messages", _headers(profile, env), body, timeout)
    try:
        return "".join(part["text"] for part in data["content"] if part.get("type", "text") == "text")
    except (KeyError, TypeError):
        raise ProviderError("unexpected response shape from messages_api endpoint") from None


def _command(profile: dict, system: str, messages: list[dict], timeout: int) -> str:
    uses_system_slot = any("{system}" in a for a in profile["command"])
    argv = [a.replace("{model}", str(profile.get("model", ""))).replace("{system}", system)
            for a in profile["command"]]
    # With a {system} slot the system text travels as its own argument; otherwise it is
    # folded into the prompt, which a model may weigh less than a real system role.
    prefix = system + "\n\n" if system and not uses_system_slot else ""
    prompt = prefix + "\n\n".join(m["content"] for m in messages)
    try:
        done = subprocess.run(argv, input=prompt, capture_output=True, text=True, timeout=timeout, check=False)  # noqa: S603
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ProviderError(f"command failed to run: {type(exc).__name__}") from None
    if done.returncode != 0:
        raise ProviderError(f"command exited with status {done.returncode}")
    return done.stdout.strip()


def _mock(profile: dict, system: str, messages: list[dict], timeout: int) -> str:
    return f"[mock:{profile.get('name', 'mock')}] " + messages[-1]["content"]


ADAPTERS: dict[str, Adapter] = {
    "chat_completions": _chat_completions,
    "messages_api": _messages_api,
    "command": _command,
    "mock": _mock,
}


def complete(profile: dict, prompt: str, system: str = "", timeout: int = 120) -> str:
    """Single entry point used by the rest of Workhorse. Validates, then dispatches."""
    problems = validate_profile(profile)
    if problems:
        raise ProviderError("; ".join(problems))
    return ADAPTERS[profile["adapter"]](profile, system, [{"role": "user", "content": prompt}], timeout)
