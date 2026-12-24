"""Playbooks built from other playbooks: `meta.extend` and `include:` steps.

Hermetic: URLs are served by a fake ``urlopen``; nothing touches the network.
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentry.cli import app
from agentry.playbook import PlaybookError, compose, load_playbook
from agentry.playbook.compose import load_composed, resolve_reference

runner = CliRunner()


def _pb(steps: list[dict] | None = None, **extra: object) -> dict:
    meta = {"name": "t", **extra.pop("meta", {})}  # type: ignore[dict-item]
    out = {"playbook": 1, "meta": meta, **extra}
    return out if steps is None else {**out, "steps": steps}


def _write(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _run(step_id: str, code: str = "pass", **extra: object) -> dict:
    return {"id": step_id, "run": [sys.executable, "-c", code], **extra}


def _ids(path: Path) -> list[str]:
    return [s.id for s in load_composed(path).playbook.steps]


@pytest.fixture
def web(monkeypatch):
    """`web[url] = playbook dict | bytes`; also records every fetched URL in `web.hits`."""

    class Web(dict):
        hits: list[str] = []
        redirects: dict[str, str] = {}

    pages = Web()
    pages.hits, pages.redirects = [], {}

    class Response(io.BytesIO):
        url = ""

    def fake(req, timeout=None, context=None):
        url = req.full_url
        pages.hits.append(url)
        if url not in pages:
            raise OSError("HTTP Error 404: Not Found")
        body = pages[url]
        resp = Response(body if isinstance(body, bytes) else json.dumps(body).encode())
        resp.url = pages.redirects.get(url, url)
        return resp

    monkeypatch.setattr(compose.urllib.request, "urlopen", fake)
    return pages


# -- extend ------------------------------------------------------------------


def test_extend_appends_steps_and_overrides_the_rest(tmp_path):
    _write(
        tmp_path / "shared" / "base.yml",
        _pb(
            [_run("one"), _run("two")],
            meta={"name": "base", "license": "MIT", "description": "old"},
            requires={"agentry": ">=0.1", "engines": ["codex"]},
            vars={
                "DIR": {"description": "Folder", "default": "a", "pattern": "[a-z]+"},
                "TOKEN": {"secret": True},
            },
            defaults={"timeout": "5m", "cwd": "sub"},
        ),
    )
    f = _write(
        tmp_path / "p.yml",
        _pb(
            [_run("three")],
            meta={"name": "mine", "description": "new", "extend": "shared/base.yml"},
            requires={"engines": ["claude"]},
            vars={"DIR": {"default": "b"}, "TOKEN": {"description": "API token"}, "NEW": {}},
            defaults={"timeout": "1h"},
        ),
    )
    c = load_composed(f)
    pb = c.playbook
    assert [s.id for s in pb.steps] == ["one", "two", "three"]
    assert (pb.meta.name, pb.meta.description, pb.meta.license) == ("mine", "new", "MIT")
    assert pb.meta.extend is None
    assert (pb.requires.agentry, pb.requires.engines) == (">=0.1", ["claude"])
    assert (pb.vars["DIR"].default, pb.vars["DIR"].pattern) == ("b", "[a-z]+")
    assert pb.vars["TOKEN"].secret, "overriding another option must not unmask a secret"
    assert set(pb.vars) == {"DIR", "TOKEN", "NEW"}
    assert (pb.defaults.timeout, pb.defaults.cwd) == ("1h", "sub")
    assert [(s.via, Path(s.location).name) for s in c.sources] == [("extend", "base.yml")]


def test_extend_chain_and_no_own_steps(tmp_path):
    _write(tmp_path / "a.yml", _pb([_run("a")]))
    _write(tmp_path / "b.yml", _pb([_run("b")], meta={"extend": "a.yml"}))
    f = _write(tmp_path / "c.yml", _pb(meta={"extend": "b.yml"}))
    assert _ids(f) == ["a", "b"]


def test_extend_never_replaces_a_step(tmp_path):
    _write(tmp_path / "a.yml", _pb([_run("same")]))
    f = _write(tmp_path / "b.yml", _pb([_run("same")], meta={"extend": "a.yml"}))
    with pytest.raises(PlaybookError, match="duplicate step id 'same'"):
        load_composed(f)


def test_steps_are_still_required_without_extend(tmp_path):
    with pytest.raises(PlaybookError, match="at least one step"):
        load_playbook(_write(tmp_path / "p.yml", _pb()))


# -- include -----------------------------------------------------------------


def test_include_expands_in_place_with_prefixed_ids(tmp_path):
    _write(
        tmp_path / "lib" / "inc.yml",
        _pb(
            [_run("x"), _run("y", timeout="9s", cwd="own")],
            vars={"WHO": {"default": "included", "pattern": ".*"}},
            defaults={"timeout": "30s", "cwd": "inc"},
        ),
    )
    f = _write(
        tmp_path / "p.yml",
        _pb(
            [
                _run("first"),
                {"id": "s", "include": "lib/inc.yml"},
                {"id": "again", "include": "lib/inc.yml"},
                _run("last"),
            ],
            vars={"WHO": {"default": "host"}},
            defaults={"timeout": "1h"},
        ),
    )
    pb = load_composed(f).playbook
    assert [s.id for s in pb.steps] == ["first", "s.x", "s.y", "again.x", "again.y", "last"]
    assert (pb.vars["WHO"].default, pb.vars["WHO"].pattern) == ("host", ".*")
    # the included file's defaults travel with its steps and don't leak to the others
    assert [(s.timeout, s.cwd) for s in pb.steps[:3]] == [
        (None, None),
        ("30s", "inc"),
        ("9s", "own"),
    ]
    assert (pb.defaults.timeout, pb.defaults.cwd) == ("1h", None)


def test_nested_include_is_relative_to_its_own_file(tmp_path):
    _write(tmp_path / "lib" / "deep" / "leaf.yml", _pb([_run("leaf")]))
    _write(tmp_path / "lib" / "mid.yml", _pb([{"id": "m", "include": "deep/leaf.yml"}]))
    f = _write(tmp_path / "p.yml", _pb([{"id": "s", "include": "lib/mid.yml"}]))
    assert _ids(f) == ["s.m.leaf"]


@pytest.mark.parametrize(
    ("step", "needle"),
    [
        ({"id": "s", "include": "x.yml", "run": "y"}, "exactly one of"),
        ({"id": "s", "include": "x.yml", "timeout": "5m"}, "timeout cannot be set on an include"),
        ({"id": "s", "include": "x.yml", "continue_on_error": True}, "continue_on_error cannot"),
        ({"id": "s", "include": "{{DIR}}/x.yml"}, "variables are not allowed"),
        ({"id": "s", "include": " "}, "path or URL"),
    ],
)
def test_invalid_include_steps_are_rejected(tmp_path, step, needle):
    with pytest.raises(PlaybookError, match=needle):
        load_playbook(_write(tmp_path / "p.yml", _pb([step])))


def test_missing_and_invalid_references_name_the_referrer(tmp_path):
    f = _write(tmp_path / "p.yml", _pb([{"id": "s", "include": "nope.yml"}]))
    with pytest.raises(PlaybookError, match=r"not found(?s:.*)included by step 's'"):
        load_composed(f)
    f = _write(tmp_path / "p.yml", _pb([_run("a")], meta={"extend": "ftp://h/x.yml"}))
    with pytest.raises(PlaybookError, match="file path or an http"):
        load_composed(f)


def test_loops_are_refused(tmp_path):
    f = _write(tmp_path / "a.yml", _pb([{"id": "s", "include": "b.yml"}]))
    _write(tmp_path / "b.yml", _pb([_run("b")], meta={"extend": "a.yml"}))
    with pytest.raises(PlaybookError, match="in a loop"):
        load_composed(f)


def test_exploding_include_trees_are_refused(tmp_path):
    _write(tmp_path / "0.yml", _pb([_run("a")]))
    for n in range(1, 8):
        inc = f"{n - 1}.yml"
        steps = [{"id": "l", "include": inc}, {"id": "r", "include": inc}]
        _write(tmp_path / f"{n}.yml", _pb(steps))
    with pytest.raises(PlaybookError, match="too many"):
        load_composed(tmp_path / "7.yml")


# -- URLs --------------------------------------------------------------------


def test_urls_and_references_relative_to_them(tmp_path, web):
    web["https://raw.githubusercontent.com/o/r/main/pb/base.yml"] = _pb(
        [_run("one"), {"id": "in", "include": "../lib/inc.yml"}]
    )
    web["https://raw.githubusercontent.com/o/r/main/lib/inc.yml"] = _pb([_run("x")])
    # a browser URL is rewritten to the raw file
    url = "https://github.com/o/r/blob/main/pb/base.yml"
    f = _write(tmp_path / "p.yml", _pb([_run("mine")], meta={"extend": url}))
    c = load_composed(f)
    assert [s.id for s in c.playbook.steps] == ["one", "in.x", "mine"]
    assert c.remote_steps == {"one", "in.x"}
    assert len(web.hits) == 2, "each URL is fetched once"


def test_same_url_twice_is_fetched_once(tmp_path, web):
    url = "https://h.example/i.yml"
    web[url] = _pb([_run("x")])
    f = _write(tmp_path / "p.yml", _pb([{"id": i, "include": url} for i in ("a", "b")]))
    assert _ids(f) == ["a.x", "b.x"] and web.hits == [url]


def test_a_remote_playbook_cannot_read_local_files():
    base = "https://h.example/d/p.yml"
    assert resolve_reference("/etc/x.yml", base) == "https://h.example/etc/x.yml"
    for ref in ("file:///etc/x.yml", "C:\\x.yml"):
        with pytest.raises(PlaybookError, match="cannot load"):
            resolve_reference(ref, base)


@pytest.mark.parametrize(
    ("body", "final", "needle"),
    [
        (None, None, "404"),
        (b"<!doctype html><p>hi", None, "web page"),
        (b"#" * (compose.MAX_PLAYBOOK_BYTES + 1), None, "larger than"),
        (b"playbook: 1", "file:///etc/passwd", "refused redirect"),
        (b"playbook: 1", "http://h.example/i.yml", "refused redirect"),
    ],
)
def test_bad_fetches_are_clear_errors(tmp_path, web, body, final, needle):
    url = "https://h.example/i.yml"
    if body is not None:
        web[url] = body
    if final:
        web.redirects[url] = final
    f = _write(tmp_path / "p.yml", _pb([{"id": "s", "include": url}]))
    with pytest.raises(PlaybookError, match=needle):
        load_composed(f)


# -- through the CLI -----------------------------------------------------------


@pytest.fixture
def project(tmp_path, monkeypatch) -> Path:
    proj = tmp_path / "proj"
    proj.mkdir()
    monkeypatch.chdir(proj)
    return proj


def _log(text: str) -> str:
    return f"open('log','a').write('{text} ')"


def test_composed_playbook_runs_in_order_in_the_project(project, tmp_path):
    lib = tmp_path / "lib"
    _write(lib / "base.yml", _pb([_run("a", _log("base-{{WHO}}"))], vars={"WHO": {}}))
    _write(lib / "inc.yml", _pb([_run("b", _log("inc-{{WHO}}"))], vars={"WHO": {}}))
    f = _write(
        project / "p.yml",
        _pb(
            [{"id": "i", "include": "../lib/inc.yml"}, _run("c", _log("own"))],
            meta={"extend": "../lib/base.yml"},
        ),
    )
    out = runner.invoke(app, ["playbook", "claude", str(f), "--var", "WHO=me", "--yes"])
    assert out.exit_code == 0, out.output
    assert (project / "log").read_text() == "base-me inc-me own "


def test_plan_lists_sources_and_full_remote_prompts(project, web):
    url = "http://h.example/i.yml"
    prompt = "\n".join(f"line {n}" for n in range(40))
    web[url] = _pb([{"id": "x", "prompt": prompt}], requires={"engines": ["codex"]})
    f = _write(project / "p.yml", _pb([{"id": "s", "include": url}]))
    out = runner.invoke(app, ["playbook", "claude", str(f), "--dry-run"])
    assert out.exit_code == 0, out.output
    flat = " ".join(out.output.split())
    assert f"include {url} (sha256" in flat
    assert "line 39" in flat, "a remote prompt has no local file to read the rest in"
    assert "plain http" in flat and "was tested with (codex)" in flat


def test_included_requires_is_enforced(project):
    _write(project / "i.yml", _pb([_run("x")], requires={"agentry": ">=99"}))
    f = _write(project / "p.yml", _pb([{"id": "s", "include": "i.yml"}]))
    out = runner.invoke(app, ["playbook", "claude", str(f), "--yes"])
    assert out.exit_code == 1 and "requires agentry >=99" in " ".join(out.output.split())
