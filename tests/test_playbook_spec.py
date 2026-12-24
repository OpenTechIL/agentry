"""The published playbook spec, the code and the `create-playbook-agentry` skill stay in step.

A published spec file is frozen; a format change gets a new `vX.Y.Z.md` and a new
``SPEC_VERSION``. These tests fail when the code accepts a key the current spec doesn't
document, or when the index, skill or template still point at another version.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from agentry import discovery
from agentry.models import ComponentType, RepositoryIndex
from agentry.playbook import load_playbook
from agentry.playbook.schema import (
    SPEC_VERSION,
    SUPPORTED_FORMATS,
    Defaults,
    Meta,
    Playbook,
    Requires,
    Step,
    VarSpec,
)
from agentry.playbook.template import BUILTIN_VARS

ROOT = Path(__file__).resolve().parent.parent
SPEC_DIR = ROOT / "docs" / "spec" / "playbook"
SPEC_FILE = SPEC_DIR / f"v{SPEC_VERSION}.md"
SKILL_DIR = ROOT / "skills" / "create-playbook-agentry"


def _spec() -> str:
    return SPEC_FILE.read_text(encoding="utf-8")


def test_spec_version_is_semver_and_its_file_exists():
    assert re.fullmatch(r"\d+\.\d+\.\d+", SPEC_VERSION)
    assert SPEC_FILE.is_file(), f"missing {SPEC_FILE}: add the spec file for SPEC_VERSION"
    text = _spec()
    assert f"| **Spec version** | `{SPEC_VERSION}` |" in text
    assert "| **Status** | Current |" in text


def test_spec_major_matches_the_newest_file_format():
    assert int(SPEC_VERSION.split(".")[0]) == max(SUPPORTED_FORMATS)
    assert f"`playbook: {max(SUPPORTED_FORMATS)}`" in _spec()


def test_spec_index_names_the_current_version_and_lists_every_file():
    index = (SPEC_DIR / "index.md").read_text(encoding="utf-8")
    assert f"**Current version: [v{SPEC_VERSION}](v{SPEC_VERSION}.md)**" in index
    for f in SPEC_DIR.glob("v*.md"):
        version = f.stem[1:]
        assert f"| [{version}]({f.name}) |" in index, f"{f.name} is not in the Versions table"


def test_exactly_one_spec_file_is_current():
    current = [
        f.name
        for f in SPEC_DIR.glob("v*.md")
        if "| **Status** | Current |" in f.read_text(encoding="utf-8")
    ]
    assert current == [SPEC_FILE.name]


def test_spec_documents_every_key_the_code_accepts():
    text = _spec()
    models = (Playbook, Requires, Meta, VarSpec, Defaults, Step)
    missing = sorted(
        f"{m.__name__}.{field}"
        for m in models
        for field in m.model_fields
        if f"`{field}`" not in text
    )
    assert not missing, f"undocumented in {SPEC_FILE.name} (new spec version needed): {missing}"


def test_spec_documents_every_builtin_var():
    text = _spec()
    assert all(f"`{name}`" in text for name in BUILTIN_VARS)


def test_skill_and_template_cite_the_current_spec():
    skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    template = (SKILL_DIR / "template.playbook.yml").read_text(encoding="utf-8")
    cite = f"docs/spec/playbook/v{SPEC_VERSION}.md"
    assert cite in skill and f"spec v{SPEC_VERSION}" in skill
    assert cite in template and f"spec v{SPEC_VERSION}" in template


def test_skill_template_is_a_valid_playbook():
    pb, _ = load_playbook(SKILL_DIR / "template.playbook.yml")
    assert pb.playbook in SUPPORTED_FORMATS


def test_repo_self_hosts_create_playbook_agentry_skill():
    found = {(d.type, d.name) for d in discovery.discover(ROOT)}
    assert (ComponentType.SKILL, "create-playbook-agentry") in found


def test_shipped_catalog_exposes_create_playbook_agentry_skill():
    path = ROOT / "registry" / "repositories.json"
    idx = RepositoryIndex.model_validate(json.loads(path.read_text(encoding="utf-8")))
    entry = idx.repositories["create-playbook-agentry"]
    assert entry.source.url == "https://github.com/OpenTechIL/agentry"
    exposed = entry.expose[0]
    assert exposed.type is ComponentType.SKILL
    assert exposed.name == "create-playbook-agentry"
    assert exposed.path == "skills/create-playbook-agentry"


BUILDER = ROOT / "docs" / "playbook-builder" / "index.html"


def _builder_registry() -> dict:
    html = BUILDER.read_text(encoding="utf-8")
    m = re.search(r'<script type="application/json" id="spec-registry">(.*?)</script>', html, re.S)
    assert m, "the builder has no #spec-registry block"
    return json.loads(m.group(1))


def test_builder_lists_every_spec_version():
    reg = _builder_registry()
    files = {f.stem[1:] for f in SPEC_DIR.glob("v*.md")}
    assert set(reg["versions"]) == files, "add/remove the version in the builder's #spec-registry"
    assert reg["current"] == SPEC_VERSION
    assert reg["versions"][SPEC_VERSION]["status"] == "current"
    for version, entry in reg["versions"].items():
        assert entry["url"].endswith(f"docs/spec/playbook/v{version}.md")
        assert entry["format"] == int(version.split(".")[0])


def test_builder_current_spec_matches_the_models():
    from agentry.playbook.schema import STEP_ID, STEP_KINDS, VAR_NAME

    entry = _builder_registry()["versions"][SPEC_VERSION]
    keys = entry["keys"]
    models = {
        "top": Playbook,
        "requires": Requires,
        "meta": Meta,
        "var": VarSpec,
        "defaults": Defaults,
        "step": Step,
    }
    for name, model in models.items():
        assert set(keys[name]) == set(model.model_fields), f"builder keys.{name} drifted"
    assert set(entry["builtins"]) == set(BUILTIN_VARS)
    assert entry["varName"] == VAR_NAME.pattern
    assert entry["stepId"] == STEP_ID.pattern
    assert entry["stepKinds"] == list(STEP_KINDS)


def test_builder_is_self_contained():
    html = BUILDER.read_text(encoding="utf-8")
    assert not re.search(r'<(script|link)[^>]+(src|href)="https?://', html), (
        "no external scripts/styles"
    )
    assert "js-yaml 4.1.0" in html
