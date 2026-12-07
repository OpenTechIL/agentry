"""Git sources are stored as shallow, single-ref clones unless ``full_clone: true``.

By default only the commit being installed is downloaded (depth 1, no other branches, no
tags). ``full_clone`` keeps the whole repo, and switching to it unshallows an existing clone.
Hermetic: local ``file://`` git repos only.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentry import resolver
from agentry.config import ConfigStore
from agentry.lockfile import load_lock
from agentry.models import Component, ComponentType, Source, SourceType
from agentry.reconcile import sync

_ENV = {
    **os.environ,
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@e.x",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@e.x",
}


def _run(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, env=_ENV, capture_output=True, text=True
    ).stdout.strip()


def _commit(repo: Path, body: str) -> str:
    (repo / "skills" / "s").mkdir(parents=True, exist_ok=True)
    (repo / "skills" / "s" / "SKILL.md").write_text(f"# s\n{body}\n", "utf-8")
    _run(repo, "add", "-A")
    _run(repo, "commit", "-qm", body)
    return _run(repo, "rev-parse", "HEAD")


@pytest.fixture
def upstream(tmp_path: Path) -> Path:
    """main has 3 commits and tag v1 on the 2nd; branch `other` has its own commit."""
    repo = tmp_path / "up"
    repo.mkdir()
    _run(repo, "init", "-q", "-b", "main")
    _commit(repo, "c1")
    _commit(repo, "c2")
    _run(repo, "tag", "-a", "v1", "-m", "v1")
    _run(repo, "checkout", "-qb", "other")
    _commit(repo, "other")
    _run(repo, "checkout", "-q", "main")
    _commit(repo, "c3")
    return repo


def _project(tmp_path: Path, upstream: Path, **source: object) -> Path:
    proj = tmp_path / "proj"
    proj.mkdir()
    store = ConfigStore.create(proj, ["claude"])
    store.add_source(
        Source(name="g", type=SourceType.GIT, url=f"file://{upstream}", **source)  # type: ignore[arg-type]
    )
    store.add_component(Component(source="g", type=ComponentType.SKILL, name="s"))
    store.save()
    return proj


def _clone(proj: Path) -> Path:
    return proj / ".agentry" / "g"


def _commits(clone: Path) -> int:
    return int(_run(clone, "rev-list", "--count", "--all"))


def _skill(proj: Path) -> str:
    return (proj / ".claude/skills/s/SKILL.md").read_text("utf-8")


def test_default_clone_is_shallow_single_branch_without_tags(tmp_path, upstream):
    proj = _project(tmp_path, upstream)
    sync(proj)
    clone = _clone(proj)
    assert _run(clone, "rev-parse", "--is-shallow-repository") == "true"
    assert _commits(clone) == 1
    assert _run(clone, "tag") == ""
    assert "other" not in _run(clone, "branch", "-a")
    assert load_lock(proj).entry("g").resolved == _run(upstream, "rev-parse", "main")
    assert "c3" in _skill(proj)


def test_shallow_tag_ref_resolves_to_its_commit(tmp_path, upstream):
    proj = _project(tmp_path, upstream, ref="v1")
    sync(proj)
    assert load_lock(proj).entry("g").resolved == _run(upstream, "rev-parse", "v1^{commit}")
    assert "c2" in _skill(proj)
    assert _commits(_clone(proj)) == 1


def test_shallow_fresh_clone_fetches_the_pinned_commit(tmp_path, upstream):
    """A teammate's lock pins an older commit: a fresh store fetches exactly that one."""
    proj = _project(tmp_path, upstream)
    sync(proj)
    old = _run(upstream, "rev-parse", "main~1")
    lock = load_lock(proj)
    lock.entry("g").resolved = old
    from agentry.lockfile import save_lock

    save_lock(proj, lock)
    resolver._remove(_clone(proj))
    sync(proj)
    assert _run(_clone(proj), "rev-parse", "HEAD") == old
    assert "c2" in _skill(proj)
    assert _commits(_clone(proj)) == 1


def test_shallow_update_advances_and_sync_is_idempotent(tmp_path, upstream):
    proj = _project(tmp_path, upstream)
    sync(proj)
    new = _commit(upstream, "c4")
    sync(proj, update=True)
    assert load_lock(proj).entry("g").resolved == new
    assert "c4" in _skill(proj)
    res = sync(proj)
    assert res.created == [] and res.updated == [] and res.removed == []


def test_abbreviated_sha_ref_falls_back_to_a_full_fetch(tmp_path, upstream):
    short = _run(upstream, "rev-parse", "--short=10", "main~1")
    proj = _project(tmp_path, upstream, ref=short)
    sync(proj)
    assert load_lock(proj).entry("g").resolved == _run(upstream, "rev-parse", "main~1")
    assert "c2" in _skill(proj)


def test_full_clone_keeps_history_branches_and_tags(tmp_path, upstream):
    proj = _project(tmp_path, upstream, full_clone=True)
    sync(proj)
    clone = _clone(proj)
    assert _run(clone, "rev-parse", "--is-shallow-repository") == "false"
    assert _commits(clone) == 4
    assert _run(clone, "tag") == "v1"
    assert "origin/other" in _run(clone, "branch", "-a")
    assert "full_clone: true" in (proj / ".agentry.yml").read_text("utf-8")


def test_switching_to_full_clone_unshallows_the_store(tmp_path, upstream):
    proj = _project(tmp_path, upstream)
    sync(proj)
    pin = load_lock(proj).entry("g").resolved
    store = ConfigStore.load(proj)
    store.doc["sources"][0]["full_clone"] = True
    store.save()
    sync(proj)
    clone = _clone(proj)
    assert _run(clone, "rev-parse", "--is-shallow-repository") == "false"
    assert _commits(clone) == 4
    assert load_lock(proj).entry("g").resolved == pin


def test_cli_source_add_full_clone_flag(tmp_path, upstream, monkeypatch):
    from agentry.cli import app

    proj = tmp_path / "proj"
    proj.mkdir()
    ConfigStore.create(proj, ["claude"]).save()
    monkeypatch.chdir(proj)
    res = CliRunner().invoke(
        app, ["source", "add", "g", f"file://{upstream}", "--full-clone"], catch_exceptions=False
    )
    assert res.exit_code == 0, res.output
    assert ConfigStore.load(proj).parsed().sources[0].full_clone is True
    assert _commits(_clone(proj)) == 4

    res = CliRunner().invoke(app, ["source", "add", "l", ".", "--local", "--full-clone"])
    assert res.exit_code == 1
