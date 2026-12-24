"""`agentry playbook`: format validation, variables, engine choice, and step execution.

Hermetic: steps run the test interpreter (`sys.executable`) instead of system tools, and
the "engine" is a tiny Python script wired in through `engine_profiles`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentry.cli import app
from agentry.config import ConfigStore
from agentry.playbook import PlaybookError, bat_script, load_playbook
from agentry.playbook.engines import choose_engine, engine_command
from agentry.playbook.runner import version_satisfies
from agentry.playbook.template import check_references, parse_assignments, render, resolve_vars

runner = CliRunner()
PY = sys.executable


def _write(path: Path, data: dict) -> Path:
    # JSON is valid YAML: writing JSON keeps the fixtures free of YAML quoting traps.
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def _pb(steps: list[dict], **extra: object) -> dict:
    return {"playbook": 1, "meta": {"name": "t"}, "steps": steps, **extra}


def _py(code: str) -> list[str]:
    return [PY, "-c", code]


@pytest.fixture
def project(tmp_path, monkeypatch) -> Path:
    proj = tmp_path / "proj"
    proj.mkdir()
    monkeypatch.chdir(proj)
    return proj


def _invoke(*args: str):
    return runner.invoke(app, ["playbook", *args])


# -- format ----------------------------------------------------------------


def test_load_valid_yaml_with_block_prompt(tmp_path):
    f = tmp_path / "p.yml"
    f.write_text(
        "playbook: 1\n"
        "requires: {agentry: '>=0.1'}\n"
        "meta: {name: kb, license: MIT, origin: [https://example.com/a]}\n"
        "vars: {DIR: {default: kb}}\n"
        "steps:\n"
        "  - id: a\n"
        "    run: [git, init]\n"
        "  - id: b\n"
        "    prompt: |\n"
        "      line one\n"
        "      folder {{DIR}}\n",
        encoding="utf-8",
    )
    pb, digest = load_playbook(f)
    assert [s.kind for s in pb.steps] == ["run", "prompt"]
    assert pb.meta.license == "MIT" and len(digest) == 64


@pytest.mark.parametrize(
    ("data", "needle"),
    [
        (_pb([{"id": "a", "run": "x", "promt": "typo"}]), "unknown key"),
        (_pb([{"id": "a"}]), "exactly one of run / agentry / prompt / include"),
        (_pb([{"id": "a", "run": "x", "prompt": "y"}]), "exactly one"),
        (_pb([{"id": "a", "run": "x"}, {"id": "a", "run": "y"}]), "duplicate step id"),
        (_pb([]), "at least one step"),
        ({**_pb([{"id": "a", "run": "x"}]), "playbook": 2}, "format 2 is not supported"),
        (_pb([{"id": "a", "run": "x"}], vars={"ENGINE": {}}), "built in"),
        (_pb([{"id": "a", "run": "x"}], vars={"lower": {}}), "UPPER_SNAKE_CASE"),
        (_pb([{"id": "a", "agentry": ["playbook", "x.yml"]}]), "cannot run another playbook"),
        (_pb([{"id": "a", "run": "x", "timeout": "soon"}]), "invalid duration"),
        ({"meta": {"name": "t"}, "steps": []}, "missing `playbook:`"),
    ],
)
def test_invalid_playbooks_are_rejected(tmp_path, data, needle):
    with pytest.raises(PlaybookError, match=needle):
        load_playbook(_write(tmp_path / "p.yml", data))


def test_missing_file_is_a_clear_error(tmp_path):
    with pytest.raises(PlaybookError, match="not found"):
        load_playbook(tmp_path / "nope.yml")


def test_version_specifiers():
    assert version_satisfies("0.4.1", ">=0.4,<1")
    assert not version_satisfies("0.3.7", ">=0.4")
    assert version_satisfies("1.0", "==1.0.0")
    assert not version_satisfies("1.2.0", "!=1.2")
    with pytest.raises(PlaybookError):
        version_satisfies("1.0", "~=1.0")


# -- variables -------------------------------------------------------------


def _loaded(tmp_path, data):
    return load_playbook(_write(tmp_path / "p.yml", data))[0]


def test_undeclared_reference_fails_before_running(tmp_path):
    pb = _loaded(tmp_path, _pb([{"id": "a", "prompt": "use {{TYPO}} and {{ENGINE}}"}]))
    with pytest.raises(PlaybookError, match=r"steps\.a\.prompt: \{\{TYPO\}\}"):
        check_references(pb)


def test_escaped_braces_are_literal():
    assert render(r"\{{X}} and {{ X }}", {"X": "v"}) == "{{X}} and v"


def test_resolution_order(tmp_path):
    pb = _loaded(
        tmp_path,
        _pb([{"id": "a", "run": "x"}], vars={k: {"default": "d"} for k in ("A", "B", "C", "D")}),
    )
    res = resolve_vars(
        pb,
        {"ENGINE": "claude"},
        cli={"A": "cli"},
        file_values={"A": "file", "B": "file"},
        environ={"AGENTRY_VAR_A": "env", "AGENTRY_VAR_B": "env", "AGENTRY_VAR_C": "env"},
    )
    assert [res.values[k] for k in "ABCD"] == ["cli", "file", "env", "d"]
    assert res.origin["C"] == "AGENTRY_VAR_C"


def test_missing_var_without_terminal_is_an_error(tmp_path):
    pb = _loaded(tmp_path, _pb([{"id": "a", "run": "x"}], vars={"NEED": {}}))
    with pytest.raises(PlaybookError, match="no value for variable"):
        resolve_vars(pb, {}, cli={}, file_values={}, environ={})


def test_missing_var_is_asked_when_interactive(tmp_path):
    pb = _loaded(tmp_path, _pb([{"id": "a", "run": "x"}], vars={"NEED": {"pattern": "[a-z]+"}}))
    answers = iter(["BAD", "good"])
    warnings: list[str] = []
    res = resolve_vars(
        pb,
        {},
        cli={},
        file_values={},
        environ={},
        ask=lambda *_: next(answers),
        warn=warnings.append,
    )
    assert res.values["NEED"] == "good" and len(warnings) == 1


def test_pattern_mismatch_from_cli_is_an_error(tmp_path):
    pb = _loaded(tmp_path, _pb([{"id": "a", "run": "x"}], vars={"N": {"pattern": "[0-9]+"}}))
    with pytest.raises(PlaybookError, match="does not match"):
        resolve_vars(pb, {}, cli={"N": "x"}, file_values={}, environ={})


def test_unknown_and_builtin_assignments_are_rejected(tmp_path):
    pb = _loaded(tmp_path, _pb([{"id": "a", "run": "x"}]))
    with pytest.raises(PlaybookError, match="unknown variable"):
        resolve_vars(pb, {}, cli={"NOPE": "1"}, file_values={}, environ={})
    with pytest.raises(PlaybookError, match="built-in"):
        resolve_vars(pb, {}, cli={"ENGINE": "x"}, file_values={}, environ={})
    with pytest.raises(PlaybookError, match="KEY=VALUE"):
        parse_assignments(["novalue"])
    assert parse_assignments(["A=x=y"]) == {"A": "x=y"}


# -- engine choice (decision 1) ---------------------------------------------


def test_engine_choice():
    assert choose_engine("codex", ["claude", "codex"]) == "codex"
    assert choose_engine(None, ["claude"]) == "claude"
    assert choose_engine("gemini", None) == "gemini"
    with pytest.raises(PlaybookError, match=r"several targets are active \(claude, codex\)"):
        choose_engine(None, ["claude", "codex"])
    with pytest.raises(PlaybookError, match="no .agentry.yml"):
        choose_engine(None, None)


def test_engine_profiles_override_builtins():
    assert engine_command("claude")[:2] == ["claude", "-p"]
    assert engine_command("claude", {"claude": ["my-claude"]}) == ["my-claude"]
    with pytest.raises(PlaybookError, match="no engine profile for 'nope'"):
        engine_command("nope")


# -- Windows `.bat` semantics (decision 4) ------------------------------------


def test_bat_script_stops_after_each_top_level_line():
    body = bat_script("echo one\nif exist x (\n  echo two\n)\nrem note\necho three ^\n  more\n")
    lines = body.split("\r\n")
    check = "if errorlevel 1 exit /b %errorlevel%"
    assert lines[:2] == ["@echo off", "chcp 65001 >nul"]
    assert lines[2:4] == ["echo one", check]
    # no check inside the ( … ) block; one after it closes
    assert lines[4:8] == ["if exist x (", "  echo two", ")", check]
    assert lines[8] == "rem note" and lines[9] == "echo three ^"
    assert lines[10:12] == ["  more", check]


# -- CLI -------------------------------------------------------------------


def test_steps_run_in_order_and_vars_are_filled(project):
    f = _write(
        project / "p.yml",
        _pb(
            [
                {"id": "one", "run": _py("open('log','a').write('one {{WHO}}\\n')")},
                {
                    "id": "two",
                    "run": _py("import os; open('log','a').write(os.environ['GREETING'])"),
                    "env": {"GREETING": "hi {{ENGINE}}"},
                },
            ],
            vars={"WHO": {}},
        ),
    )
    out = _invoke("claude", str(f), "--var", "WHO=me", "--yes")
    assert out.exit_code == 0, out.output
    assert (project / "log").read_text() == "one me\nhi claude"
    assert "done" in out.output


def test_first_failure_stops_the_run(project):
    f = _write(
        project / "p.yml",
        _pb(
            [
                {"id": "ok", "run": _py("pass")},
                {"id": "boom", "run": _py("raise SystemExit(3)")},
                {"id": "never", "run": _py("open('never','w')")},
            ]
        ),
    )
    out = _invoke("claude", str(f), "--yes")
    assert out.exit_code == 3
    assert "Step 'boom' failed (exit code 3)" in out.output
    assert "1 of 3" in out.output
    assert not (project / "never").exists()


def test_continue_on_error_goes_on(project):
    f = _write(
        project / "p.yml",
        _pb(
            [
                {"id": "boom", "run": _py("raise SystemExit(1)"), "continue_on_error": True},
                {"id": "after", "run": _py("open('after','w')")},
            ]
        ),
    )
    out = _invoke("claude", str(f), "--yes")
    assert out.exit_code == 0, out.output
    assert (project / "after").exists()


def test_dry_run_runs_nothing_and_marks_unset_vars(project):
    f = _write(
        project / "p.yml",
        _pb([{"id": "a", "run": _py("open('ran','w')")}], vars={"NEED": {}}),
    )
    out = _invoke("claude", str(f), "--dry-run")
    assert out.exit_code == 0, out.output
    assert not (project / "ran").exists()
    assert "Dry run" in out.output and "<unset: NEED>" in out.output
    assert "spec v" in out.output  # the plan names the spec version it was checked against


def test_without_yes_and_without_terminal_nothing_runs(project):
    f = _write(project / "p.yml", _pb([{"id": "a", "run": _py("open('ran','w')")}]))
    out = _invoke("claude", str(f))
    assert out.exit_code == 1
    assert "re-run with --yes" in out.output
    assert not (project / "ran").exists()


def test_secret_values_are_masked_in_the_plan(project):
    f = _write(
        project / "p.yml",
        _pb(
            [{"id": "a", "run": [PY, "-c", "pass", "{{TOKEN}}"]}], vars={"TOKEN": {"secret": True}}
        ),
    )
    out = _invoke("claude", str(f), "--var", "TOKEN=s3cr3t", "--yes")
    assert out.exit_code == 0, out.output
    assert "s3cr3t" not in out.output and "****" in out.output


def test_agentry_step_runs_in_process_with_engine_var(project):
    f = _write(
        project / "p.yml", _pb([{"id": "init", "agentry": ["init", "--target", "{{ENGINE}}"]}])
    )
    out = _invoke("codex", str(f), "--yes")
    assert out.exit_code == 0, out.output
    assert ConfigStore.load(project).parsed().targets == ["codex"]


def test_agentry_step_usage_error_fails_the_step(project):
    f = _write(project / "p.yml", _pb([{"id": "bad", "agentry": ["init", "--no-such-flag"]}]))
    out = _invoke("claude", str(f), "--yes")
    assert out.exit_code == 2, out.output
    assert "Step 'bad' failed" in out.output


def test_failing_agentry_step_stops_the_run(project):
    f = _write(
        project / "p.yml",
        _pb(
            [
                {"id": "rm", "agentry": ["remove", "x/skill/y"]},
                {"id": "n", "run": _py("open('n','w')")},
            ]
        ),
    )
    out = _invoke("claude", str(f), "--yes")  # no .agentry.yml: `remove` exits 1
    assert out.exit_code == 1
    assert not (project / "n").exists()


def test_engine_is_inferred_from_the_single_active_target(project):
    ConfigStore.create(project, ["gemini"]).save()
    f = _write(
        project / "p.yml", _pb([{"id": "a", "run": _py("open('e','w').write('{{ENGINE}}')")}])
    )
    out = _invoke(str(f), "--yes")
    assert out.exit_code == 0, out.output
    assert (project / "e").read_text() == "gemini"


def test_engine_required_with_several_active_targets(project):
    ConfigStore.create(project, ["claude", "codex"]).save()
    f = _write(project / "p.yml", _pb([{"id": "a", "run": _py("pass")}]))
    out = _invoke(str(f), "--yes")
    assert out.exit_code == 1
    assert "several targets are active" in out.output


def test_engine_required_without_a_project(project):
    f = _write(project / "p.yml", _pb([{"id": "a", "run": _py("pass")}]))
    out = _invoke(str(f), "--yes")
    assert out.exit_code == 1 and "cannot be inferred" in out.output


def _fake_engine(project: Path) -> Path:
    script = project / "fake_engine.py"
    script.write_text(
        "import sys\n"
        "prompt = sys.stdin.buffer.read().decode('utf-8')  # agentry sends UTF-8\n"
        "open('prompt.txt', 'wb').write(prompt.encode('utf-8'))\n"
        "print('engine got', len(prompt), 'chars')\n"
        "sys.exit(5 if 'FAIL' in prompt else 0)\n",
        encoding="utf-8",
    )
    return script


def _with_engine_profile(project: Path, script: Path) -> None:
    store = ConfigStore.create(project, ["claude"])
    store.doc["engine_profiles"] = {"claude": {"command": [PY, str(script)]}}
    store.save()


def test_prompt_step_sends_the_prompt_on_stdin(project):
    _with_engine_profile(project, _fake_engine(project))
    prompt = 'Build the wiki in `{{DIR}}`\nשלום & 100% ^ "quoted"\n'
    f = _write(
        project / "p.yml", _pb([{"id": "kb", "prompt": prompt}], vars={"DIR": {"default": "kb"}})
    )
    out = _invoke(str(f), "--yes")
    assert out.exit_code == 0, out.output
    # byte-exact: UTF-8, and no \n → \r\n translation on Windows
    assert (project / "prompt.txt").read_bytes() == prompt.replace("{{DIR}}", "kb").encode("utf-8")
    assert "engine got" in out.output


def test_prompt_step_success_is_only_the_exit_code(project):
    _with_engine_profile(project, _fake_engine(project))
    f = _write(
        project / "p.yml",
        _pb([{"id": "kb", "prompt": "please FAIL"}, {"id": "n", "run": _py("open('n','w')")}]),
    )
    out = _invoke(str(f), "--yes")
    assert out.exit_code == 5
    assert not (project / "n").exists()


def test_missing_engine_cli_fails_before_any_step(project):
    store = ConfigStore.create(project, ["claude"])
    store.doc["engine_profiles"] = {"claude": {"command": ["definitely-not-installed-xyz"]}}
    store.save()
    f = _write(
        project / "p.yml",
        _pb([{"id": "first", "run": _py("open('first','w')")}, {"id": "p", "prompt": "hi"}]),
    )
    out = _invoke(str(f), "--yes")
    assert out.exit_code == 1 and "not found on PATH" in out.output
    assert not (project / "first").exists()


def test_timeout_kills_the_step(project):
    f = _write(
        project / "p.yml",
        _pb([{"id": "slow", "run": _py("import time; time.sleep(30)"), "timeout": "0.5s"}]),
    )
    out = _invoke("claude", str(f), "--yes")
    assert out.exit_code == 124
    assert "timed out" in out.output


def test_missing_cwd_fails_the_step(project):
    f = _write(project / "p.yml", _pb([{"id": "a", "run": _py("pass"), "cwd": "nope"}]))
    out = _invoke("claude", str(f), "--yes")
    assert out.exit_code == 1 and "working directory does not exist" in out.output


def test_requires_agentry_version_is_enforced(project):
    f = _write(
        project / "p.yml", _pb([{"id": "a", "run": _py("pass")}], requires={"agentry": ">=99"})
    )
    out = _invoke("claude", str(f), "--yes")
    assert out.exit_code == 1 and "requires agentry >=99" in out.output


def test_urls_are_not_supported_yet(project):
    out = _invoke("claude", "https://example.com/p.yml", "--yes")
    assert out.exit_code == 1 and "not supported yet" in out.output


def test_vars_file(project):
    (project / "vars.yml").write_text("WHO: file\n", encoding="utf-8")
    f = _write(
        project / "p.yml",
        _pb([{"id": "a", "run": _py("open('w','w').write('{{WHO}}')")}], vars={"WHO": {}}),
    )
    out = _invoke("claude", str(f), "--vars-file", "vars.yml", "--yes")
    assert out.exit_code == 0, out.output
    assert (project / "w").read_text() == "file"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX `sh -e` semantics")
def test_multiline_shell_run_stops_at_first_failing_line(project):
    f = _write(project / "p.yml", _pb([{"id": "sh", "run": "touch a\nfalse\ntouch b\n"}]))
    out = _invoke("claude", str(f), "--yes")
    assert out.exit_code == 1
    assert (project / "a").exists() and not (project / "b").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows `.bat` semantics")
def test_multiline_bat_run_stops_at_first_failing_line(project):  # pragma: no cover
    f = _write(
        project / "p.yml",
        _pb([{"id": "bat", "run": "type nul > a\nexit /b 4\ntype nul > b\n"}]),
    )
    out = _invoke("claude", str(f), "--yes")
    assert out.exit_code == 4
    assert (project / "a").exists() and not (project / "b").exists()
