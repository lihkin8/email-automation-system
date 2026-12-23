import os
import shutil
import subprocess

import pytest

UUID = "11111111-2222-3333-4444-555555555555"


def _node_is_new_enough() -> bool:
    node = shutil.which("node", path=os.environ.get("TEST_NODE_DIR") or None)
    check = "const [a,b]=process.versions.node.split('.').map(Number);process.exit(a>22||(a===22&&b>=19)?0:1)"
    return bool(node) and subprocess.run([node, "-e", check]).returncode == 0


needs_node = pytest.mark.skipif(
    not _node_is_new_enough() and not os.environ.get("CI"),
    reason="needs Node 22.19+: set TEST_NODE_DIR",
)


@pytest.fixture
def ready(box):
    box.setup()
    box.forget_calls()
    return box


def test_refuses_an_old_node_and_says_what_to_do(ready):
    node = ready.bin / "node"
    node.write_text("#!/bin/sh\n[ \"$1\" = --version ] && echo v21.0.0 && exit 0\nexit 1\n")
    node.chmod(0o755)
    env_dir = os.environ.pop("TEST_NODE_DIR", None)
    try:
        result = ready.run("tracker.sh", "--yes")
    finally:
        if env_dir:
            os.environ["TEST_NODE_DIR"] = env_dir

    assert result.returncode == 1
    assert "Node 22.19 or later" in result.stderr
    assert ready.calls("wrangler") == []


@needs_node
def test_deploys_the_worker_with_its_database(ready):
    tracked = (ready.root / "tracker/wrangler.jsonc").read_text()

    result = ready.ok("tracker.sh", "--yes")

    generated = (ready.root / "tracker/wrangler.generated.jsonc").read_text()
    assert f'"database_id": "{UUID}"' in generated
    assert (ready.root / "tracker/wrangler.jsonc").read_text() == tracked
    ready.git("check-ignore", "-q", "tracker/wrangler.generated.jsonc")
    commands = ready.commands("wrangler")
    order = ["d1 create", "d1 migrations apply", "deploy", "secret put"]
    positions = [next(i for i, c in enumerate(commands) if c.startswith(step)) for step in order]
    assert positions == sorted(positions)
    secrets_put = {
        c["argv"][2]: c["stdin"] for c in ready.calls("wrangler") if c["argv"][:2] == ["secret", "put"]
    }
    assert secrets_put == {
        "APP_URL": "https://email-automation-123456789012.us-west1.run.app",
        "TRACKING_FORWARD_TOKEN": ready.secret("TRACKING_FORWARD_TOKEN"),
    }
    assert "TRACKING_BASE_URL=https://open-tracker.someone.workers.dev" in result.stdout
    (pixel,) = ready.calls("curl")
    assert "--head" in pixel["argv"]


@needs_node
def test_running_again_reuses_the_database(ready):
    ready.ok("tracker.sh", "--yes")
    ready.forget_calls()

    ready.ok("tracker.sh", "--yes")

    assert not any(c.startswith("d1 create") for c in ready.commands("wrangler"))


@needs_node
def test_asks_before_changing_anything(ready):
    result = ready.run("tracker.sh", answer="n\n")

    assert result.returncode == 1
    assert {c.split()[0] for c in ready.commands("wrangler")} == {"whoami"}


@needs_node
def test_says_to_log_in_when_signed_out(ready):
    result = ready.run("tracker.sh", "--yes", STUB_FAIL="wrangler whoami")

    assert result.returncode == 1 and "wrangler login" in result.stderr
    assert len(ready.calls("wrangler")) == 1


@needs_node
def test_a_pixel_that_does_not_answer_is_an_error(ready):
    result = ready.run("tracker.sh", "--yes", STUB_PIXEL="500 text/html")

    assert result.returncode == 1 and "did not answer" in result.stderr


def test_needs_the_token_setup_makes(box):
    result = box.run("tracker.sh", "--yes")

    assert result.returncode == 1
    assert "setup.sh" in result.stderr
