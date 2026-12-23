"""A throwaway copy of the repository's deployment files, run against stubs.

Nothing here contacts Google or Cloudflare. Needs bash, git, openssl and, for
the tracker, Node 22.19 or later (set TEST_NODE_DIR to its bin folder if the
one on PATH is older).
"""
import base64
import json
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PROJECT = "acme-mail-4821"

SMOKE_STUB = """#!/usr/bin/env bash
printf '{"tool": "smoke", "argv": ["%s"]}\\n' "$1" >>"$STUB_LOG"
[ -z "${STUB_SMOKE_FAILS:-}" ]
"""


def _dummy_secrets() -> dict[str, str]:
    """Made up on each run, so that no secret-shaped text is committed."""
    password = secrets.token_hex(12)
    return {
        "DATABASE_URL": f"postgresql://app:{password}@db.invalid/neondb",
        "GOOGLE_CLIENT_ID": f"{secrets.token_hex(6)}.apps.test",
        "GOOGLE_CLIENT_SECRET": secrets.token_hex(16),
        "FERNET_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
        "R2_ACCOUNT_ID": secrets.token_hex(16),
        "R2_ACCESS_KEY_ID": secrets.token_hex(16),
        "R2_SECRET_ACCESS_KEY": secrets.token_hex(32),
        "R2_BUCKET_NAME": "resumes",
    }


class Sandbox:
    def __init__(self, root: Path):
        self.root = root / "repo"
        self.bin = root / "bin"
        self.home = root / "home"
        self.log = root / "calls.jsonl"
        self.state_file = root / "state.json"
        self.secrets = _dummy_secrets()
        self.config = self.root / "deploy/gcp/config.env"
        self.secrets_file = self.root / "deploy/gcp/secrets.env"
        self._build_repository()
        self.bin.mkdir()
        self.home.mkdir()
        (root / "tmp").mkdir()
        self.tmp = root / "tmp"
        for name in ("gcloud", "wrangler", "curl"):
            stub = self.bin / name
            stub.write_text(f"#!{sys.executable}\n" + (Path(__file__).parent / "stub.py").read_text())
            stub.chmod(0o755)
        self.write_config()
        self.write_secrets()

    def _build_repository(self):
        ignore = shutil.ignore_patterns(
            "tests", "config.env", "secrets.env", "__pycache__"
        )
        shutil.copytree(REPO / "deploy", self.root / "deploy", ignore=ignore)
        for path in (".gitignore", "Dockerfile", "tracker/wrangler.jsonc"):
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / path, target)
        smoke = self.root / ".github/scripts/smoke.sh"
        smoke.parent.mkdir(parents=True)
        smoke.write_text(SMOKE_STUB)
        smoke.chmod(0o755)
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@test.invalid", "commit", "-qm", "start")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)

    def write_config(self, **values):
        values = {"PROJECT_ID": PROJECT, **values}
        self.config.write_text("".join(f"{k}={v}\n" for k, v in values.items()))

    def write_secrets(self):
        self.secrets_file.write_text("".join(f"{k}={v}\n" for k, v in self.secrets.items()))

    def run(self, script: str, *args: str, answer: str = "", **env) -> subprocess.CompletedProcess:
        node_dir = os.environ.get("TEST_NODE_DIR", "")
        path = os.pathsep.join(filter(None, [str(self.bin), node_dir, os.environ["PATH"]]))
        return subprocess.run(
            ["/bin/bash", str(self.root / "deploy" / script), *args],
            cwd=self.root,
            input=answer,
            capture_output=True,
            text=True,
            timeout=60,
            env={
                "PATH": path,
                "HOME": str(self.home),
                "TMPDIR": str(self.tmp),
                "STUB_LOG": str(self.log),
                "STUB_STATE": str(self.state_file),
                "RETRY_SLEEP": "0",
                "WRANGLER": "wrangler",
                **env,
            },
        )

    def ok(self, script: str, *args: str, **env) -> subprocess.CompletedProcess:
        result = self.run(script, *args, **env)
        assert result.returncode == 0, result.stdout + result.stderr
        return result

    def setup(self, *args, **env):
        return self.ok("gcp/setup.sh", "--yes", *args, **env)

    def deploy(self, *args, **env):
        return self.run("gcp/deploy.sh", "--yes", *args, **env)

    def calls(self, tool: str | None = None) -> list[dict]:
        if not self.log.exists():
            return []
        found = [json.loads(line) for line in self.log.read_text().splitlines()]
        return [c for c in found if tool is None or c["tool"] == tool]

    def commands(self, tool: str = "gcloud") -> list[str]:
        return [" ".join(a for a in c["argv"] if not a.startswith("-")) for c in self.calls(tool)]

    def forget_calls(self):
        self.log.unlink(missing_ok=True)

    @property
    def state(self) -> dict:
        return json.loads(self.state_file.read_text())

    def secret(self, name: str) -> str:
        lines = self.secrets_file.read_text().splitlines()
        values = [line.split("=", 1)[1] for line in lines if line.startswith(f"{name}=")]
        return values[-1] if values else ""


@pytest.fixture
def box(tmp_path) -> Sandbox:
    return Sandbox(tmp_path)


def changes(commands: list[str]) -> list[str]:
    """The calls that would change something."""
    reads = (" describe", " list", " access")
    return [c for c in commands if not any(word in f" {c}" for word in reads)]
