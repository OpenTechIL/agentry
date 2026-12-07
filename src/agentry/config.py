"""Read/write ``.agentry.yml`` with comment-preserving round trips.

The store keeps the raw ruamel document (so user comments and key order survive
edits) and exposes a validated :class:`~agentry.models.Config` view for logic.
All mutations edit the raw document in place.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from .models import (
    Component,
    ComponentType,
    Config,
    GeneratorSpec,
    ProfileRule,
    Registry,
    Source,
    SourceType,
)
from .progname import prog

CONFIG_NAME = ".agentry.yml"
LOCK_NAME = ".agentry.lock"
STORE_DIR = ".agentry"
MANIFEST_NAME = ".manifest.json"

# The curated catalog `agentry init` seeds into a new project, so `agentry add <name>` resolves
# out of the box. Drop it with `agentry catalog remove agentry` (or `init --no-default-catalog`).
DEFAULT_CATALOG_NAME = "agentry"
DEFAULT_CATALOG_URL = (
    "https://raw.githubusercontent.com/OpenTechIL/agentry/refs/heads/main/"
    "registry/repositories.json"
)


def _yaml() -> YAML:
    y = YAML()
    y.preserve_quotes = True
    y.indent(mapping=2, sequence=4, offset=2)
    y.default_flow_style = False
    # Never fold long scalars (catalog URLs) onto a continuation line.
    y.width = 4096
    return y


class ConfigStore:
    """Owns the on-disk ``.agentry.yml`` for a project root."""

    def __init__(self, root: Path, doc: CommentedMap):
        self.root = root
        self.doc = doc

    # -- construction -----------------------------------------------------

    @classmethod
    def path_for(cls, root: Path) -> Path:
        return root / CONFIG_NAME

    @classmethod
    def exists(cls, root: Path) -> bool:
        return cls.path_for(root).is_file()

    @classmethod
    def load(cls, root: Path) -> ConfigStore:
        path = cls.path_for(root)
        if not path.is_file():
            raise FileNotFoundError(
                f"No {CONFIG_NAME} found in {root}. Run `{prog()} init` first "
                f"(agentry reads config from the current directory, so run it from the "
                f"project root)."
            )
        doc = _yaml().load(path.read_text(encoding="utf-8")) or CommentedMap()
        return cls(root, doc)

    @classmethod
    def create(
        cls, root: Path, targets: list[str], *, default_catalog: bool = False
    ) -> ConfigStore:
        """Build a fresh config document.

        ``default_catalog`` registers agentry's curated catalog under
        :data:`DEFAULT_CATALOG_NAME`; the CLI turns it on for user-facing installs.
        """
        doc = CommentedMap()
        doc["version"] = 1
        doc["targets"] = CommentedSeq(targets)
        doc["sources"] = CommentedSeq()
        doc["components"] = CommentedSeq()
        store = cls(root, doc)
        if default_catalog:
            store.add_repository(Registry(name=DEFAULT_CATALOG_NAME, location=DEFAULT_CATALOG_URL))
        doc.yaml_set_start_comment(
            "agentry — AI agent dependencies for this project.\n"
            "Declare sources and components here; run `agentry sync` to install.\n"
        )
        return store

    # -- validated view ---------------------------------------------------

    def parsed(self) -> Config:
        return Config.model_validate(_plain(self.doc))

    # -- mutation helpers -------------------------------------------------

    def _seq(self, key: str) -> CommentedSeq:
        if key not in self.doc or self.doc[key] is None:
            self.doc[key] = CommentedSeq()
        return self.doc[key]

    def add_source(self, source: Source) -> None:
        sources = self._seq("sources")
        if any(s.get("name") == source.name for s in sources):
            raise ValueError(f"source '{source.name}' already exists")
        item = CommentedMap()
        item["name"] = source.name
        item["type"] = source.type.value
        if source.type is SourceType.GIT:
            item["url"] = source.url
            item["ref"] = source.ref
            if source.full_clone:
                item["full_clone"] = True
        else:
            item["path"] = source.path
        if source.subdir:
            item["subdir"] = source.subdir
        if source.pinned_by:
            item["pinned_by"] = source.pinned_by
        if source.profiles:
            item["profiles"] = CommentedMap(
                (t, CommentedMap((c.value, _profile_rule_map(r)) for c, r in rules.items()))
                for t, rules in source.profiles.items()
            )
        sources.append(item)

    def set_source_ref(self, name: str, ref: str, *, pinned_by: str | None = None) -> bool:
        """Point source ``name`` at ``ref`` (and record or clear ``pinned_by``). True if found."""
        for s in self._seq("sources"):
            if s.get("name") == name:
                s["ref"] = ref
                if pinned_by:
                    s["pinned_by"] = pinned_by
                elif "pinned_by" in s:
                    del s["pinned_by"]
                return True
        return False

    def remove_source(self, name: str) -> bool:
        sources = self._seq("sources")
        before = len(sources)
        kept = [s for s in sources if s.get("name") != name]
        sources[:] = kept
        # Also drop components that belonged to it.
        comps = self._seq("components")
        comps[:] = [c for c in comps if c.get("source") != name]
        return len(sources) != before

    def add_repository(self, registry: Registry) -> None:
        repos = self._seq("repositories")
        if any(r.get("name") == registry.name for r in repos):
            raise ValueError(f"repository catalog '{registry.name}' already exists")
        item = CommentedMap()
        item["name"] = registry.name
        item["location"] = registry.location
        repos.append(item)

    def remove_repository(self, name: str) -> bool:
        repos = self._seq("repositories")
        before = len(repos)
        repos[:] = [r for r in repos if r.get("name") != name]
        return len(repos) != before

    def add_target(self, name: str) -> bool:
        """Append ``name`` to ``targets:`` if not already present. Returns True if added."""
        targets = self._seq("targets")
        if name in targets:
            return False
        targets.append(name)
        return True

    def merge_target_profiles(self, profiles: dict[str, dict[ComponentType, ProfileRule]]) -> bool:
        """Merge per-target profile rules into ``target_profiles``, never clobbering existing.

        Keyed by ``target -> ComponentType.value -> rule``. A rule is written only when that
        ``(target, type)`` slot is absent, so a user-customized profile (or a re-add of the
        same repo) is left untouched. Returns True if anything was written.
        """
        if not profiles:
            return False
        if "target_profiles" not in self.doc or self.doc["target_profiles"] is None:
            self.doc["target_profiles"] = CommentedMap()
        root = self.doc["target_profiles"]
        changed = False
        for target, rules in profiles.items():
            tmap = root.setdefault(target, CommentedMap())
            for ctype, rule in rules.items():
                key = ctype.value if isinstance(ctype, ComponentType) else str(ctype)
                if key in tmap:
                    continue  # respect an existing/user-customized rule
                tmap[key] = _profile_rule_map(rule)
                changed = True
        return changed

    def add_component(self, comp: Component) -> None:
        comps = self._seq("components")
        if any(_comp_ref(c) == comp.ref for c in comps):
            return  # already declared; idempotent
        item = CommentedMap()
        item["source"] = comp.source
        item["type"] = comp.type.value
        item["name"] = comp.name
        item["enabled"] = comp.enabled
        if comp.targets is not None:
            item["targets"] = CommentedSeq(comp.targets)
        if comp.path is not None:
            item["path"] = comp.path
        if comp.keep:
            item["keep"] = CommentedSeq(comp.keep)
        if comp.transform is not None:
            tr = CommentedMap()
            tr["provider"] = comp.transform.provider
            if comp.transform.prompt is not None:
                tr["prompt"] = comp.transform.prompt
            item["transform"] = tr
        if comp.generate is not None:
            item["generate"] = _generate_cmap(comp.generate)
        comps.append(item)

    def update_component(self, ref: str, changes: dict[str, object]) -> dict[str, tuple]:
        """Set ``changes`` (``path`` and/or ``generate``) on a declared component, in place.

        Round-trip: only the fields whose value differs are written; comments, key order and
        every other field (``enabled``, ``targets``, ``keep``, …) are left alone. Returns
        ``{field: (old, new)}`` for what actually changed (empty if nothing did, or if ``ref``
        isn't declared).
        """
        for c in self._seq("components"):
            if _comp_ref(c) != ref:
                continue
            done: dict[str, tuple] = {}
            for key, value in changes.items():
                old = c.get(key)
                if key == "generate" and isinstance(value, GeneratorSpec):
                    # Compare by value, not YAML shape: `setup: []`, flow vs block style and
                    # key order are all the same spec and must not count as a change.
                    old_spec = _as_generator(old)
                    if old_spec == value:
                        continue
                    c[key] = _generate_cmap(value)
                    done[key] = (old_spec, value)
                elif old != value:
                    c[key] = value
                    done[key] = (old, value)
            return done
        return {}

    def remove_component(self, ref: str) -> bool:
        comps = self._seq("components")
        before = len(comps)
        comps[:] = [c for c in comps if _comp_ref(c) != ref]
        return len(comps) != before

    def set_enabled(self, ref: str, enabled: bool) -> bool:
        for c in self._seq("components"):
            if _comp_ref(c) == ref:
                c["enabled"] = enabled
                return True
        return False

    def add_keep(self, ref: str, entry: str) -> bool | None:
        """Append ``entry`` to a component's ``keep:`` list (round-trip, idempotent).

        Returns True if added, False if already present, None if ``ref`` is not declared.
        """
        for c in self._seq("components"):
            if _comp_ref(c) == ref:
                keep = c.get("keep")
                if keep is None:
                    keep = CommentedSeq()
                    c["keep"] = keep
                if entry in keep:
                    return False
                keep.append(entry)
                return True
        return None

    # -- persistence ------------------------------------------------------

    def dumps(self) -> str:
        buf = io.StringIO()
        _yaml().dump(self.doc, buf)
        return buf.getvalue()

    def save(self) -> None:
        # Validate before writing so we never persist a broken config.
        self.parsed()
        self.path_for(self.root).write_text(self.dumps(), encoding="utf-8")


def _as_generator(raw: object) -> GeneratorSpec | None:
    """A stored ``generate:`` value as a spec (None if unset or not a valid spec)."""
    if raw is None:
        return None
    try:
        return GeneratorSpec.model_validate(_plain(raw))
    except ValueError:
        return None


def _generate_cmap(spec: GeneratorSpec) -> CommentedMap:
    gen = CommentedMap()
    if spec.setup:
        gen["setup"] = CommentedSeq(CommentedSeq(cmd) for cmd in spec.setup)
    gen["command"] = CommentedSeq(spec.command)
    gen["produces"] = CommentedSeq(spec.produces)
    return gen


def _comp_ref(c: dict) -> str:
    return f"{c.get('source')}/{c.get('type')}/{c.get('name')}"


def _profile_rule_map(rule: ProfileRule) -> CommentedMap:
    """Serialize a :class:`ProfileRule` to a CommentedMap of its set (non-None) fields."""
    item = CommentedMap()
    item["strategy"] = rule.strategy.value
    for field in ("dest", "file", "pointer", "rewrite_from", "rewrite_to"):
        value = getattr(rule, field)
        if value is not None:
            item[field] = value
    if rule.link_from != "artifact":
        item["link_from"] = rule.link_from
    if "identity" in rule.model_fields_set:
        item["identity"] = rule.identity
    if "tool_keys" in rule.model_fields_set:
        # Present-but-empty is an opt-out from the built-in's keys; keep it on round-trip.
        item["tool_keys"] = CommentedMap(rule.tool_keys)
    return item


def _plain(obj: Any) -> Any:
    """Recursively convert ruamel CommentedMap/Seq into plain dict/list."""
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_plain(v) for v in obj]
    return obj
