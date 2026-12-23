"""What stops the scripts before they touch anything."""
import pytest

from conftest import PROJECT, changes

SCRIPTS = ["gcp/setup.sh", "gcp/deploy.sh", "tracker.sh"]


@pytest.mark.parametrize("script", SCRIPTS)
@pytest.mark.parametrize(
    "project", ["", "your-project-id", "my-project", "replace-me", "<project>", "Bad_Id"]
)
def test_refuses_a_missing_or_placeholder_project(box, script, project):
    box.write_config(PROJECT_ID=project)

    result = box.run(script, "--yes")

    assert result.returncode == 1
    assert "PROJECT_ID" in result.stderr
    assert box.calls() == []


@pytest.mark.parametrize("script", SCRIPTS)
def test_refuses_without_a_config_file_and_ignores_the_environment(box, script):
    box.config.unlink()

    result = box.run(script, "--yes", PROJECT_ID=PROJECT, CLOUDSDK_CORE_PROJECT="someone-else")

    assert result.returncode == 1
    assert "config.env.example" in result.stderr
    assert box.calls() == []


def test_the_example_config_is_refused_as_it_is(box):
    box.config.write_text((box.root / "deploy/gcp/config.env.example").read_text())

    assert box.run("gcp/setup.sh", "--yes").returncode == 1
    assert box.calls() == []


def test_the_config_file_is_read_not_executed(box, tmp_path):
    marker = tmp_path / "ran"
    box.write_config(BUDGET_AMOUNT=f"$(touch {marker})")

    assert box.run("gcp/setup.sh", "--yes").returncode == 1
    assert not marker.exists()


@pytest.mark.parametrize(
    "setting, value",
    [
        ("REQUEST_TIMEOUT", "300"),
        ("MIN_INSTANCES", "3"),
        ("BASE_URL", "http://plain.test"),
        ("BASE_URL", "https://app.test/path"),
        ("GITHUB_REPOSITORY", "owner/name' || true || '"),
        ("PROJECT", "typo"),
    ],
)
def test_refuses_settings_that_cannot_work(box, setting, value):
    box.write_config(**{setting: value})

    assert box.run("gcp/setup.sh", "--yes").returncode == 1
    assert box.calls() == []


@pytest.mark.parametrize("answer", ["", "n\n", "no\n"])
def test_asks_first_and_changes_nothing_without_a_yes(box, answer):
    result = box.run("gcp/setup.sh", answer=answer)

    assert result.returncode == 1
    for shown in (f"Project: {PROJECT}", "Account: someone@test.invalid", "Region:  us-west1"):
        assert shown in result.stdout
    assert changes(box.commands()) == []


def test_a_yes_at_the_question_proceeds(box):
    assert box.run("gcp/setup.sh", answer="y\n").returncode == 0


def test_deploy_asks_first_too(box):
    box.setup()
    box.forget_calls()

    result = box.run("gcp/deploy.sh", answer="n\n")

    assert result.returncode == 1
    assert changes(box.commands()) == []


def test_every_gcloud_call_names_the_project(box):
    box.write_config(GITHUB_REPOSITORY="someone/app")
    box.setup()
    box.setup()
    assert box.deploy().returncode == 0
    assert box.deploy().returncode == 0
    assert box.deploy("--rollback").returncode == 0
    box.ok("tracker.sh", "--yes")

    calls = box.calls("gcloud")
    assert len(calls) > 80
    for call in calls:
        assert f"--project={PROJECT}" in call["argv"], call["argv"]
        assert call["argv"][0] not in ("config", "init"), "changes gcloud's defaults"


def test_no_secret_is_ever_an_argument_or_printed(box):
    box.write_config(GITHUB_REPOSITORY="someone/app", LEGACY_KEEPALIVE_URL="https://old.test")
    outputs = [box.setup(), box.setup()]
    outputs += [box.deploy(), box.deploy(), box.ok("tracker.sh", "--yes")]

    generated = ["JWT_SECRET", "INTERNAL_JOB_TOKEN", "TRACKING_FORWARD_TOKEN"]
    values = [box.secrets[n] for n in ("DATABASE_URL", "GOOGLE_CLIENT_SECRET", "FERNET_KEY",
                                       "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")]
    values += [box.secret(n) for n in generated]
    assert all(values)
    shown = "".join(o.stdout + o.stderr for o in outputs)
    arguments = "\n".join(" ".join(c["argv"]) for c in box.calls())
    for value in values:
        assert value not in arguments
        assert value not in shown
    assert not list(box.tmp.iterdir()), "temporary files were left behind"
