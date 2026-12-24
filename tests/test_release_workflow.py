"""Exercise the release gate with stubbed GitHub API responses."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from ruamel.yaml import YAML

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/release-binaries.yml"
COMMIT = "a" * 40
DEFINITION = YAML(typ="safe").load(WORKFLOW.read_text(encoding="utf-8"))
JOBS = DEFINITION["jobs"]


@pytest.mark.skipif(os.name == "nt" or not shutil.which("timeout"), reason="Ubuntu runner tools")
@pytest.mark.parametrize(
    ("tag", "comparison", "ci_result", "expected_calls", "allowed"),
    [
        ("v1.2.3", "ahead", "success", ["compare", "ci", "ci"], True),
        ("v1.2.3", "identical", "success", ["compare", "ci", "ci"], True),
        ("v1.2.3", "diverged", "success", ["compare"], False),
        ("v1.2.3", "behind", "success", ["compare"], False),
        ("v1.2.3", "ahead", "failure", ["compare", "ci", "ci"], False),
        ("v1.2.3", "ahead", "cancelled", ["compare", "ci", "ci"], False),
        ("v1.2.3", "ahead", "api-error", ["compare", "ci", "ci"], False),
        ("v1.2.3-rc.1", "ahead", "success", [], False),
        ('v1.2.3"$unexpected"', "ahead", "success", [], False),
        (None, "ahead", "success", [], True),
    ],
)
def test_release_gate(
    tmp_path: Path,
    tag: str | None,
    comparison: str,
    ci_result: str,
    expected_calls: list[str],
    allowed: bool,
) -> None:
    gh = tmp_path / "gh"
    gh.write_text(
        """#!/bin/bash
set -eu
if [[ "$*" == "api repos/example/agentry/compare/$GITHUB_SHA...main --jq .status" ]]; then
    echo compare >> calls
    echo "$COMPARISON"
    exit
fi
[[ "$*" == "api --method GET repos/example/agentry/actions/workflows/ci.yml/runs -f branch=main -f event=push -f head_sha=$GITHUB_SHA -F per_page=100 --jq "* ]]
echo ci >> calls
# The first poll has no completed CI run.
if [[ ! -f polled ]]; then
    touch polled
    exit
fi
[[ "$CI_RESULT" != api-error ]]
echo "$CI_RESULT"
""",
        encoding="utf-8",
    )
    sleep = tmp_path / "sleep"
    sleep.write_text("#!/bin/bash\nexit 0\n", encoding="utf-8")
    gh.chmod(0o755)
    sleep.chmod(0o755)
    output = tmp_path / "output"
    output.touch()
    calls = tmp_path / "calls"
    calls.touch()
    result = subprocess.run(
        ["bash", "-c", JOBS["validate"]["steps"][0]["run"]],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "GITHUB_SHA": COMMIT,
            "GITHUB_REPOSITORY": "example/agentry",
            "GITHUB_REF_NAME": tag or "feature/dry-run",
            "GITHUB_REF_TYPE": "tag" if tag else "branch",
            "GITHUB_EVENT_NAME": "push" if tag else "workflow_dispatch",
            "GITHUB_OUTPUT": str(output),
            "COMPARISON": comparison,
            "CI_RESULT": ci_result,
            "LC_ALL": "C",
        },
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    assert (result.returncode == 0) is allowed, result.stdout + result.stderr
    assert calls.read_text(encoding="utf-8").splitlines() == expected_calls
    expected = "version=1.2.3\n" if allowed and tag else ""
    assert output.read_text(encoding="utf-8") == expected


def test_release_workflow_permissions_and_shell_inputs() -> None:
    assert DEFINITION["permissions"] == {}
    assert JOBS["validate"]["if"] == (
        "github.event_name == 'workflow_dispatch' || (github.event.created && !github.event.deleted)"
    )
    assert set(JOBS["build"]["needs"]) == {"validate", "dependency-scan"}
    assert JOBS["dependency-scan"]["needs"] == "validate"
    assert JOBS["release"]["needs"] == "build"
    assert set(JOBS["homebrew"]["needs"]) == {"validate", "release"}
    assert JOBS["release"]["environment"] == "release"
    assert JOBS["homebrew"]["environment"] == "homebrew-release"
    for name, job in JOBS.items():
        if name == "release":
            assert job["permissions"] == {"contents": "write", "id-token": "write"}
        else:
            assert set(job["permissions"].values()) == {"read"}
        if name in {"release", "homebrew"}:
            assert job["if"] == "github.event_name == 'push' && github.ref_type == 'tag'"
        for step in job["steps"]:
            expressions = re.findall(r"\$\{\{(.*?)\}\}", step.get("run", ""))
            assert all(
                expression.strip().startswith(("matrix.", "runner.")) for expression in expressions
            )


# The step only runs on Ubuntu. macOS has a `sha256sum` too, but without `--check --strict`.
@pytest.mark.skipif(sys.platform != "linux", reason="Linux runner tools")
def test_linux_packaging_rejects_tampered_nfpm_before_install(tmp_path: Path) -> None:
    for name, script in {
        "curl": 'printf "tampered" > "$4"',
        "sudo": 'touch "$RUNNER_TEMP/executed-installer"',
    }.items():
        tool = tmp_path / name
        tool.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
        tool.chmod(0o755)
    step = next(
        step for step in JOBS["build"]["steps"] if step.get("name") == "Build Linux packages"
    )
    result = subprocess.run(
        ["bash", "-c", step["run"]],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "RUNNER_TEMP": str(tmp_path),
        },
        timeout=5,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (tmp_path / "nfpm_2.41.3_amd64.deb").read_text(encoding="utf-8") == "tampered"
    assert result.returncode != 0
    assert "FAILED" in result.stdout
    assert not (tmp_path / "executed-installer").exists()


def test_ci_and_release_share_the_read_only_dependency_scan() -> None:
    ci = YAML(typ="safe").load(WORKFLOW.with_name("ci.yml").read_text(encoding="utf-8"))
    assert {"pull_request", "schedule"} <= ci["on"].keys()
    for job in (ci["jobs"]["dependency-scan"], JOBS["dependency-scan"]):
        assert job["permissions"] == {"contents": "read"}
        assert job["steps"][0]["with"]["persist-credentials"] is False
        assert job["steps"][-1]["uses"] == "./.github/actions/dependency-scan"
