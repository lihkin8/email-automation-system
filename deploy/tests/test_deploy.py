import pytest

from conftest import PROJECT


@pytest.fixture
def ready(box):
    box.setup()
    box.forget_calls()
    return box


def _deploys(box):
    return [c for c in box.calls("gcloud") if c["argv"][:2] == ["run", "deploy"]]


def _traffic_moves(box):
    return [c["argv"] for c in box.calls("gcloud") if "update-traffic" in c["argv"]]


def _serving(box):
    return box.state["service"]["serving"]


def test_the_first_deploy(ready):
    result = ready.deploy()

    assert result.returncode == 0, result.stdout + result.stderr
    (deploy,) = _deploys(ready)
    assert "--no-traffic" not in deploy["argv"]
    assert "--allow-unauthenticated" in deploy["argv"]
    for flag in ("--region=us-west1", "--memory=512Mi", "--max-instances=2", "--min=0",
                 "--timeout=420", "--concurrency=40",
                 "--set-secrets=/secrets/app.env=email-automation-env:latest"):
        assert flag in deploy["argv"], flag
    env = deploy["files"]["env-vars-file"]
    for line in (
        "ENV_FILE: '/secrets/app.env'",
        "BASE_URL: 'https://email-automation-123456789012.us-west1.run.app'",
        "JOB_BACKEND: 'cloud_tasks'",
        f"CLOUD_TASKS_QUEUE: 'projects/{PROJECT}/locations/us-west1/queues/email-automation-send'",
        "TRUSTED_PROXY: 'true'",
    ):
        assert line in env
    assert "TRACKING_BASE_URL" not in env
    assert _serving(ready) == "email-automation-00001"
    assert "OAuth redirect URI" in result.stdout


def test_migrations_then_deploy_then_smoke_then_traffic(ready):
    ready.deploy()
    ready.forget_calls()

    assert ready.deploy().returncode == 0

    order = [
        " ".join(c["argv"][:3]) if c["tool"] == "gcloud" else c["tool"]
        for c in ready.calls()
        if c["tool"] != "curl"
    ]
    wanted = ["run jobs execute", "run deploy email-automation", "smoke", "run services update-traffic"]
    positions = [order.index(step) for step in wanted]
    assert positions == sorted(positions)
    (deploy,) = _deploys(ready)
    assert "--no-traffic" in deploy["argv"]
    assert "--allow-unauthenticated" not in deploy["argv"]
    assert _serving(ready) == "email-automation-00002"
    (smoke,) = ready.calls("smoke")
    assert smoke["argv"][0].startswith("https://c-")


def test_a_failed_migration_stops_before_deploying(ready):
    ready.deploy()
    ready.forget_calls()

    result = ready.deploy(STUB_FAIL="gcloud run jobs execute")

    assert result.returncode == 1
    assert "migrations failed" in result.stderr
    assert _deploys(ready) == [] and _traffic_moves(ready) == []
    assert _serving(ready) == "email-automation-00001"


def test_a_failed_smoke_test_leaves_traffic_alone(ready):
    ready.deploy()
    ready.forget_calls()

    result = ready.deploy(STUB_SMOKE_FAILS="1")

    assert result.returncode == 1
    assert "traffic was not moved" in result.stderr
    assert not [a for argv in _traffic_moves(ready) for a in argv if a.startswith("--to-")]
    assert _serving(ready) == "email-automation-00001"


def test_a_first_deploy_that_fails_can_be_run_again(ready):
    assert ready.deploy(STUB_FAIL="gcloud run deploy").returncode == 1

    assert ready.deploy().returncode == 0


def test_a_failed_build_stops_before_migrating(ready):
    result = ready.deploy(STUB_FAIL="gcloud builds submit")

    assert result.returncode == 1
    assert not any(c.startswith("run jobs") for c in ready.commands())


def test_not_being_able_to_list_services_is_not_a_first_deploy(ready):
    ready.deploy()
    ready.forget_calls()

    result = ready.deploy(STUB_FAIL="gcloud run services list")

    assert result.returncode == 1
    assert _deploys(ready) == []


def test_refuses_to_deploy_before_setup(box):
    result = box.deploy()

    assert result.returncode == 1 and "setup.sh" in result.stderr


def test_refuses_uncommitted_changes(ready):
    (ready.root / "Dockerfile").write_text("FROM scratch\n")

    result = ready.deploy()

    assert result.returncode == 1 and "uncommitted changes" in result.stderr
    assert ready.calls("gcloud") == []


def test_uploads_neither_secrets_nor_config(ready):
    assert ready.deploy().returncode == 0
    committed = ready.state["uploaded"]
    (ready.root / "new-file.txt").write_text("x")

    assert ready.deploy("--allow-dirty").returncode == 0

    dirty = ready.state["uploaded"]
    assert "new-file.txt" in dirty and "new-file.txt" not in committed
    for uploaded in (committed, dirty):
        assert "Dockerfile" in uploaded and "deploy/gcp/cloudbuild.yaml" in uploaded
        assert "deploy/gcp/secrets.env" not in uploaded
        assert "deploy/gcp/config.env" not in uploaded


def test_a_commit_already_built_is_not_built_again(ready):
    ready.deploy()
    ready.forget_calls()

    ready.deploy()

    assert not any(c.startswith("builds submit") for c in ready.commands())


def test_the_tracker_address_is_passed_on_once_set(ready):
    ready.write_config(TRACKING_BASE_URL="https://open-tracker.someone.workers.dev/")

    ready.deploy()

    (deploy,) = _deploys(ready)
    assert "TRACKING_BASE_URL: 'https://open-tracker.someone.workers.dev'" in deploy["files"]["env-vars-file"]


def test_rollback_goes_back_and_forward_again(ready):
    ready.deploy()
    ready.deploy()

    result = ready.deploy("--rollback")

    assert result.returncode == 0, result.stderr
    assert "does NOT undo database migrations" in result.stdout
    assert _serving(ready) == "email-automation-00001"
    assert ready.deploy("--rollback").returncode == 0
    assert _serving(ready) == "email-automation-00002"


def test_rollback_checks_the_apps_own_address(ready):
    ready.deploy()
    ready.deploy()
    ready.forget_calls()

    ready.deploy("--rollback")

    (check,) = ready.calls("curl")
    assert check["argv"][-1] == "https://email-automation-123456789012.us-west1.run.app/health"


def test_rollback_to_a_named_revision(ready):
    for _ in range(3):
        ready.deploy()

    assert ready.deploy("--rollback", "email-automation-00001").returncode == 0

    assert _serving(ready) == "email-automation-00001"


def test_rollback_without_an_earlier_version_says_how(ready):
    ready.deploy()

    result = ready.deploy("--rollback")

    assert result.returncode == 1 and "revisions list" in result.stderr


def test_only_the_previous_version_keeps_an_address_of_its_own(ready):
    ready.deploy()
    ready.deploy()
    assert ready.state["service"]["tags"] == {"previous": "email-automation-00001"}

    ready.deploy(STUB_SMOKE_FAILS="1")

    assert ready.state["service"]["tags"] == {"previous": "email-automation-00001"}


def test_the_migration_job_reads_the_same_secret_file(ready):
    ready.deploy()

    (job,) = [c for c in ready.calls("gcloud") if c["argv"][:3] == ["run", "jobs", "deploy"]]
    for flag in ("--command=alembic", "--args=upgrade,head", "--max-retries=0",
                 "--set-env-vars=ENV_FILE=/secrets/app.env"):
        assert flag in job["argv"]
