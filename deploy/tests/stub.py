"""Stands in for gcloud, wrangler and curl, chosen by the name it is run as.

It records every call in STUB_LOG and keeps what was "created" in STUB_STATE, so
that running a script twice behaves as it would against the real service.
STUB_FAIL makes the first call whose words start with it fail.
"""
import json
import os
import sys
from pathlib import Path

STATE_FILE = Path(os.environ["STUB_STATE"])
state = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}
tool = Path(sys.argv[0]).name
argv = sys.argv[1:]
words = [a for a in argv if not a.startswith("-")]
flags = dict(a[2:].split("=", 1) if "=" in a else (a[2:], "") for a in argv if a.startswith("--"))


def done(output="", code=0, error=""):
    STATE_FILE.write_text(json.dumps(state))
    if output:
        print(output)
    if error:
        print(error, file=sys.stderr)
    sys.exit(code)


def record(**extra):
    with open(os.environ["STUB_LOG"], "a") as log:
        log.write(json.dumps({"tool": tool, "argv": argv, **extra}) + "\n")


files = {
    name: Path(flags[name]).read_text()
    for name in ("flags-file", "env-vars-file", "data-file", "policy", "lifecycle-file")
    if name in flags
}
stdin = sys.stdin.read() if tool == "wrangler" and argv[:2] == ["secret", "put"] else None
record(files=files, stdin=stdin)

failing = os.environ.get("STUB_FAIL")
if failing and f"{tool} {' '.join(words)}".startswith(failing):
    done(code=1, error=f"ERROR: injected failure of {failing}")

resources = state.setdefault("resources", [])


def curl():
    if "--head" in argv:
        done(os.environ.get("STUB_PIXEL", "200 image/gif"))
    done()


def wrangler():
    databases = state.setdefault("databases", [])
    if words[:1] == ["whoami"]:
        done("You are logged in.")
    if words[:2] == ["d1", "list"]:
        done(json.dumps(databases))
    if words[:2] == ["d1", "create"]:
        if any(d["name"] == words[2] for d in databases):
            done(code=1, error="already exists")
        databases.append({"name": words[2], "uuid": "11111111-2222-3333-4444-555555555555"})
        done("created")
    if words[:1] == ["deploy"]:
        done("Deployed open-tracker\n  https://open-tracker.someone.workers.dev\n  schedule: */5")
    done()


def secret_commands(verb, rest):
    versions = state.setdefault("versions", [])  # Oldest first.
    if verb == "list":
        done("\n".join(f"{v['n']},{v['state']}" for v in reversed(versions)))
    if verb == "add":
        versions.append(
            {"n": len(versions) + 1, "state": "ENABLED", "data": files["data-file"]}
        )
        done()
    version = next(v for v in versions if str(v["n"]) == rest[0])
    if version["state"] == "DESTROYED":
        done(code=1, error="version is destroyed")
    if verb == "access":
        if version["state"] != "ENABLED":
            done(code=1, error="version is disabled")
        Path(flags["out-file"]).write_text(version["data"])
    elif verb == "disable":
        version["state"] = "DISABLED"
    elif verb == "destroy":
        version.update(state="DESTROYED", data="")
    done()


def run_commands():
    service = state.get("service")
    if words[:3] == ["run", "services", "list"]:
        done(flags["filter"].split("=")[1] if service else "")
    if words[:3] == ["run", "jobs", "execute"] or words[:3] == ["run", "jobs", "deploy"]:
        done()
    if words[:2] == ["run", "deploy"]:
        name = words[2]
        if not service:
            if "no-traffic" in flags:
                done(code=1, error="--no-traffic not supported when creating a service")
            service = state["service"] = {"revisions": 0, "tags": {}, "serving": None}
        service["revisions"] += 1
        revision = f"{name}-{service['revisions']:05d}"
        service["tags"][flags["tag"]] = revision
        if "no-traffic" not in flags:
            service["serving"] = revision
        done()
    if words[:3] == ["run", "services", "describe"]:
        rows = []
        if service["serving"]:
            rows.append(f",,{service['serving']},100")
        rows += [
            f"{tag},https://{tag}---app.run.app,{revision},"
            for tag, revision in service["tags"].items()
        ]
        done("\n".join(rows))
    if words[:3] == ["run", "services", "update-traffic"]:
        if "update-tags" in flags:
            tag, revision = flags["update-tags"].split("=")
            service["tags"][tag] = revision
        if "remove-tags" in flags:
            for tag in flags["remove-tags"].split(","):
                del service["tags"][tag]
        if "to-revisions" in flags:
            service["serving"] = flags["to-revisions"].split("=")[0]
        done()
    done(code=1, error=f"unexpected: {argv}")


def gcloud():
    if words[:2] == ["auth", "list"]:
        done("someone@test.invalid")
    if words[:2] == ["projects", "describe"]:
        done("123456789012")
    if words[:3] == ["billing", "projects", "describe"]:
        if "billingEnabled" in flags["format"]:
            done(os.environ.get("STUB_BILLING", "True"))
        done("billingAccounts/000000-000000-000000")
    if words[:3] == ["billing", "accounts", "describe"]:
        done(os.environ.get("STUB_CURRENCY", "USD"))
    if words[:3] == ["billing", "budgets", "list"]:
        done("budgets/1" if "budget" in resources else "")
    if words[:3] == ["billing", "budgets", "create"]:
        resources.append("budget")
        done()
    if words[0] == "run":
        run_commands()
    if words[:2] == ["secrets", "versions"]:
        secret_commands(words[2], words[3:])
    if words[:4] == ["artifacts", "docker", "images", "describe"]:
        done(code=0 if words[4] in state.setdefault("images", []) else 1)
    if words[:2] == ["builds", "submit"]:
        source = Path(words[2])
        state["uploaded"] = sorted(
            str(p.relative_to(source)) for p in source.rglob("*") if p.is_file()
        )
        state.setdefault("images", []).append(flags["substitutions"].split("=", 1)[1])
        done()
    if words[:2] == ["services", "enable"] or "add-iam-policy-binding" in words:
        done()
    if "set-cleanup-policies" in words:
        done()

    # Everything else is "<kind> describe|create|update NAME".
    for position, word in enumerate(words):
        if word in ("describe", "create", "create-oidc", "update", "update-oidc"):
            kind = words[:position]
            rest = [w for w in words[position + 1 :] if w != "http"]
            # A service account is created by name and looked up by address.
            key = " ".join(kind + [rest[0].split("@")[0]])
            if word == "describe":
                done(code=0 if key in resources else 1)
            if word.startswith("create"):
                if key in resources:
                    done(code=1, error=f"ALREADY_EXISTS: {key}")
                resources.append(key)
                done()
            if key not in resources:
                done(code=1, error=f"NOT_FOUND: {key}")
            done()
    done(code=1, error=f"unexpected: {argv}")


{"curl": curl, "wrangler": wrangler, "gcloud": gcloud}[tool]()
