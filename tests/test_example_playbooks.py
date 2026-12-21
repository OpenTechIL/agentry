"""The example playbooks, the catalog that lists them, and the builder that loads them agree.

`examples/playbooks/` holds published example playbooks; `registry/repositories.json` lists
each one under ``playbooks`` with the raw URL the visual builder fetches. Every example must
load and pass the reference check, and the catalog must list exactly the files that exist.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentry.config import DEFAULT_CATALOG_URL
from agentry.models import RepositoryIndex
from agentry.playbook import load_playbook
from agentry.playbook.schema import SPEC_VERSION
from agentry.playbook.template import check_references

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples" / "playbooks"
CATALOG = ROOT / "registry" / "repositories.json"
BUILDER = ROOT / "docs" / "playbook-builder" / "index.html"
RAW_BASE = "https://raw.githubusercontent.com/OpenTechIL/agentry/refs/heads/main/"
FILES = sorted(EXAMPLES.glob("*.playbook.yml"))


def _catalog() -> RepositoryIndex:
    return RepositoryIndex.model_validate(json.loads(CATALOG.read_text(encoding="utf-8")))


def test_there_are_twenty_examples():
    assert len(FILES) == 20


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_example_is_a_valid_playbook(path: Path):
    pb, _ = load_playbook(path)
    check_references(pb)  # every {{NAME}} is declared or built in
    assert path.name == f"{pb.meta.name}.playbook.yml"
    text = path.read_text(encoding="utf-8")
    assert f"# spec v{SPEC_VERSION}" in text, "note the spec version in a YAML comment"
    assert f"docs/spec/playbook/v{SPEC_VERSION}.md" in text


def test_catalog_lists_exactly_the_examples():
    listed = _catalog().playbooks
    assert set(listed) == {p.name.removesuffix(".playbook.yml") for p in FILES}


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_catalog_entry_matches_its_file(path: Path):
    pb, _ = load_playbook(path)
    entry = _catalog().playbooks[pb.meta.name]
    assert entry.url == f"{RAW_BASE}examples/playbooks/{path.name}"
    assert entry.summary == pb.meta.description
    assert entry.spec == SPEC_VERSION
    assert entry.tags, "give each catalog playbook at least one tag for search"
    assert set(entry.engines) <= set(pb.requires.engines if pb.requires else [])


def test_catalog_without_playbooks_still_loads():
    assert RepositoryIndex.model_validate({"version": 1, "repositories": {}}).playbooks == {}


def test_builder_reads_the_default_catalog():
    html = BUILDER.read_text(encoding="utf-8")
    assert DEFAULT_CATALOG_URL in html, "the builder's catalog URL drifted from the CLI default"
