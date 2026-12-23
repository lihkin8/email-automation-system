import json
import stat

import pytest

from conftest import changes

GENERATED = ["INTERNAL_JOB_TOKEN", "TRACKING_FORWARD_TOKEN", "JWT_SECRET"]


def _versions(box):
    return [v["state"] for v in box.state["versions"]]


def test_creates_what_the_app_needs(box):
    result = box.setup()

    commands = box.commands()
    for wanted in (
        "services enable", "artifacts repositories create", "iam service-accounts create",
        "storage buckets create", "secrets create", "tasks queues create",
        "scheduler jobs create http", "billing budgets create",
    ):
        assert any(c.startswith(wanted) for c in commands), wanted
    assert "https://email-automation-123456789012.us-west1.run.app" in result.stdout
    assert not any("workload-identity" in c for c in commands)


def test_running_again_creates_nothing_and_stores_no_new_secret(box):
    box.write_config(GITHUB_REPOSITORY="someone/app")
    box.setup()
    box.forget_calls()

    result = box.setup()

    again = [c for c in box.commands() if " create" in c or "versions add" in c]
    assert again == []
    assert "The secret is up to date." in result.stdout
    assert _versions(box) == ["ENABLED"]


@pytest.mark.parametrize(
    "step",
    ["gcloud services enable", "gcloud secrets versions add", "gcloud tasks queues create",
     "gcloud scheduler jobs create", "gcloud iam service-accounts create"],
)
def test_can_be_run_again_after_failing_part_way(box, step):
    assert box.run("gcp/setup.sh", "--yes", STUB_FAIL=step).returncode != 0

    box.setup()


def test_makes_the_random_secrets_and_keeps_them(box):
    box.setup()
    first = [box.secret(name) for name in GENERATED]

    box.setup()

    assert [box.secret(name) for name in GENERATED] == first
    assert all(len(value) == 64 for value in first) and len(set(first)) == 3
    assert stat.S_IMODE(box.secrets_file.stat().st_mode) == 0o600
    assert box.state["versions"][0]["data"] == box.secrets_file.read_text()


def test_takes_the_stored_tokens_when_the_local_file_lacks_them(box):
    box.setup()
    first = [box.secret(name) for name in GENERATED]
    box.write_secrets()  # As on another computer.

    box.setup()

    assert [box.secret(name) for name in GENERATED] == first


def test_a_file_without_a_final_newline_is_not_damaged(box):
    box.secrets_file.write_text(box.secrets_file.read_text().rstrip("\n"))

    box.setup()

    assert box.secret("R2_BUCKET_NAME") == "resumes"


def test_the_fernet_key_is_never_made_up(box):
    del box.secrets["FERNET_KEY"]
    box.write_secrets()

    result = box.run("gcp/setup.sh", "--yes")

    assert result.returncode == 1
    assert "never generated here" in result.stderr
    assert changes(box.commands()) == []
    assert box.secret("FERNET_KEY") == ""


def test_a_changed_fernet_key_is_refused_unless_meant(box):
    box.setup()
    box.secrets["FERNET_KEY"] = "A" * 43 + "="
    box.write_secrets()

    result = box.run("gcp/setup.sh", "--yes")
    assert result.returncode == 1
    assert "differs from the one already stored" in result.stderr
    assert _versions(box) == ["ENABLED"]

    box.setup("--replace-fernet-key")
    assert _versions(box) == ["DISABLED", "ENABLED"]


def test_keeps_one_old_version_disabled_and_destroys_the_rest(box):
    for number in range(4):
        box.secrets["R2_BUCKET_NAME"] = f"resumes-{number}"
        box.write_secrets()
        box.setup()

    assert _versions(box) == ["DESTROYED", "DESTROYED", "DISABLED", "ENABLED"]


@pytest.mark.parametrize(
    "line, message",
    [
        ("BASE_URL=https://old.onrender.test", "does not belong here"),
        ("FRONTEND_URL=https://old.netlify.test", "does not belong here"),
        ("not a setting", "is not NAME=value"),
        ("JWT_SECRET=your-jwt-secret-here", "placeholder"),
        ("INTERNAL_JOB_TOKEN=short", "at least 16"),
    ],
)
def test_refuses_a_secrets_file_that_would_break_the_app(box, line, message):
    with box.secrets_file.open("a") as file:
        file.write(line + "\n")

    result = box.run("gcp/setup.sh", "--yes")

    assert result.returncode == 1
    assert message in result.stderr
    assert changes(box.commands()) == []


@pytest.mark.parametrize("name", ["DATABASE_URL", "GOOGLE_CLIENT_ID", "R2_BUCKET_NAME"])
def test_refuses_a_secrets_file_with_something_missing(box, name):
    del box.secrets[name]
    box.write_secrets()

    result = box.run("gcp/setup.sh", "--yes")

    assert result.returncode == 1 and name in result.stderr


def test_refuses_a_secrets_file_that_git_tracks(box):
    box.git("add", "-f", "deploy/gcp/secrets.env")

    result = box.run("gcp/setup.sh", "--yes")

    assert result.returncode == 1 and "tracked by git" in result.stderr


def test_warns_about_a_secrets_file_git_would_pick_up(box):
    other = box.root / "my-secrets.env"
    other.write_text(box.secrets_file.read_text())
    box.write_config(SECRETS_FILE="my-secrets.env")

    result = box.setup()

    assert "not ignored" in result.stderr


def test_the_job_token_reaches_the_scheduler_through_a_file(box):
    box.setup()

    jobs = [c for c in box.calls("gcloud") if "flags-file" in c["files"]]

    (sweep,) = jobs
    assert "email-automation-sweep" in sweep["argv"]
    assert box.secret("INTERNAL_JOB_TOKEN") in sweep["files"]["flags-file"]
    assert sweep["files"]["flags-file"].startswith("--headers:")


def test_github_sign_in_is_limited_to_this_repository_main_and_workflow(box):
    box.write_config(GITHUB_REPOSITORY="someone/app")

    box.setup()

    (provider,) = [c for c in box.calls("gcloud") if "create-oidc" in c["argv"]]
    condition = next(a for a in provider["argv"] if a.startswith("--attribute-condition="))
    assert condition.split("=", 1)[1] == (
        "assertion.repository == 'someone/app' && assertion.ref == 'refs/heads/main' && "
        "assertion.workflow_ref == 'someone/app/.github/workflows/deploy.yml@refs/heads/main'"
    )


def test_the_deployer_cannot_read_the_secret_or_change_access(box):
    box.setup()

    granted = {}
    for call in box.calls("gcloud"):
        if "add-iam-policy-binding" not in call["argv"]:
            continue
        flags = dict(a[2:].split("=", 1) for a in call["argv"] if a.startswith("--") and "=" in a)
        granted.setdefault(flags["member"].split(":")[1].split("@")[0], set()).add(flags["role"])

    assert granted["email-automation-run"] == {
        "roles/secretmanager.secretAccessor", "roles/cloudtasks.enqueuer"
    }
    deployer = granted["email-automation-deploy"]
    assert not {r for r in deployer if "secretmanager" in r or "admin" in r.lower()
                and r != "roles/storage.objectAdmin" or r in ("roles/owner", "roles/editor")}
    assert json.dumps(sorted(granted["email-automation-build"])) == json.dumps(
        ["roles/artifactregistry.writer", "roles/logging.logWriter", "roles/storage.objectViewer"]
    )


@pytest.mark.parametrize(
    "env, config, message",
    [
        ({"STUB_CURRENCY": "INR"}, {}, "not known to be in US dollars"),
        ({"STUB_FAIL": "gcloud billing budgets list"}, {}, "may not manage budgets"),
        ({"STUB_FAIL": "gcloud billing budgets create"}, {}, "creating it was refused"),
        ({"STUB_FAIL": "gcloud billing projects describe"}, {}, "could not be read"),
    ],
)
def test_a_budget_that_cannot_be_set_is_only_a_warning(box, env, config, message):
    result = box.setup(**env)

    assert message in result.stderr
    assert "Next: deploy/gcp/deploy.sh" in result.stdout


def test_another_currency_gets_the_amount_given(box):
    box.write_config(BUDGET_AMOUNT="80")

    box.setup(STUB_CURRENCY="INR")

    (budget,) = [c for c in box.calls("gcloud") if "create" in c["argv"] and "budgets" in c["argv"]]
    assert "--budget-amount=80" in budget["argv"]


def test_stops_if_billing_is_off(box):
    result = box.run("gcp/setup.sh", "--yes", STUB_BILLING="False")

    assert result.returncode == 1 and "no billing account" in result.stderr
    assert changes(box.commands()) == []
