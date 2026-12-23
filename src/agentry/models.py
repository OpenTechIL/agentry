"""Typed data models for agentry's config, lockfile and manifest.

These mirror the on-disk shapes:

* :class:`Config`   -> ``.agentry.yml``   (hand-editable intent, committed)
* :class:`Lock`     -> ``.agentry.lock``  (resolved SHAs, generated, committed)
* :class:`Manifest` -> ``.agentry/.manifest.json`` (what is installed, gitignored)
* :class:`SourceDescriptor` -> ``<source-repo>/agentry.yaml`` (optional self-description)

Target identifiers are plain strings so brand-new AI tools can be defined entirely
in config (``target_profiles``). The three built-ins are exposed as constants.
"""

from __future__ import annotations

from enum import Enum
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator


class ComponentType(str, Enum):
    """Kinds of AI components agentry can manage."""

    SKILL = "skill"
    AGENT = "agent"
    COMMAND = "command"
    TOOL = "tool"
    HOOK = "hook"
    MCP = "mcp"


class Strategy(str, Enum):
    """How a component is installed into a target tool."""

    LINK = "link"  # symlink a file/dir from the store into the tool's dir
    COPY = (
        "copy"  # copy a file/dir from the store into the tool's dir (self-contained, committable)
    )
    MERGE = "merge"  # inject a JSON fragment into the tool's config file
    GENERATE = "generate"  # run the component's own installer command; track produced files
    LINK_MERGE = "link+merge"  # symlink a script dir AND merge its config, rewriting paths


#: File-based component types install via symlink; the rest merge into config.
LINK_TYPES = frozenset(
    {ComponentType.SKILL, ComponentType.AGENT, ComponentType.COMMAND, ComponentType.TOOL}
)
MERGE_TYPES = frozenset({ComponentType.HOOK, ComponentType.MCP})

#: Whether a component type is a directory (vs a single file) in a source repo.
TYPE_IS_DIR: dict[ComponentType, bool] = {
    ComponentType.SKILL: True,
    ComponentType.AGENT: False,
    ComponentType.COMMAND: False,
    ComponentType.TOOL: True,
    ComponentType.HOOK: False,
    ComponentType.MCP: False,
}

#: File extension for file-based component types (dir types have none).
TYPE_EXT: dict[ComponentType, str] = {
    ComponentType.AGENT: ".md",
    ComponentType.COMMAND: ".md",
    ComponentType.HOOK: ".json",
    ComponentType.MCP: ".json",
}


def strategy_for(ctype: ComponentType) -> Strategy:
    return Strategy.MERGE if ctype in MERGE_TYPES else Strategy.LINK


class SourceType(str, Enum):
    GIT = "git"
    LOCAL = "local"


# -- target identifiers (open set) ---------------------------------------

#: Target id type alias. Any non-empty string is valid; built-ins below ship by default.
TargetName = str


class Target:
    """Namespace of built-in target tool ids (one per driver in ``agentry.drivers``)."""

    CLAUDE = "claude"
    OPENCODE = "opencode"
    CURSOR = "cursor"
    CODEX = "codex"
    GEMINI = "gemini"
    WINDSURF = "windsurf"
    KIMI = "kimi"
    COPILOT = "copilot"
    KIRO = "kiro"
    #: Tool-neutral Agent-Skills layout (.agents/skills); portable across AGENTS.md-aware tools.
    AGENTS = "agents"


BUILTIN_TARGET_NAMES: frozenset[str] = frozenset(
    {
        Target.CLAUDE,
        Target.OPENCODE,
        Target.CURSOR,
        Target.CODEX,
        Target.GEMINI,
        Target.WINDSURF,
        Target.KIMI,
        Target.COPILOT,
        Target.KIRO,
        Target.AGENTS,
    }
)

#: AI-harness slugs that, used as a filename suffix (e.g. ``hooks-cursor.json``), mark a
#: config fragment as belonging to that harness rather than the canonical (Claude) one.
#: Used only for MERGE_TYPES (hooks/mcp) to route per-harness variants to their target.
KNOWN_HARNESS_SLUGS: frozenset[str] = frozenset(
    {"claude", "opencode", "cursor", "codex", "gemini", "kimi", "pi", "windsurf", "copilot", "kiro"}
)


# -- config ---------------------------------------------------------------


class Source(BaseModel):
    """A place components come from: a git repo or a local directory."""

    name: str
    type: SourceType
    url: str | None = None
    path: str | None = None
    ref: str = "main"  # branch / tag / commit for git sources
    # Subdirectory within the source repo where components live (monorepo support).
    # Discovery and artifact resolution happen relative to <source-root>/<subdir>.
    subdir: str | None = None
    # Git sources only. By default the store keeps a shallow, single-ref clone: just the
    # commit being installed (no other branches, tags or history). ``full_clone: true``
    # keeps a complete clone instead — for a source whose tooling needs git history.
    full_clone: bool = False
    # The catalog (a Claude plugin marketplace) whose ``sha`` this source's ``ref`` came
    # from. ``agentry update`` leaves such a pin in place and says so; re-running
    # ``agentry add <plugin>`` takes the marketplace's current pin (ADR-002 M1).
    pinned_by: str | None = None
    # Per-source install overrides, same shape and validation as ``target_profiles``:
    # ``{target: {type: rule}}``. They apply only to this source's components, over the
    # project's ``target_profiles`` and the built-in (ADR-002 A) — e.g. a Claude plugin's
    # hooks link the plugin root. Removed with the source.
    profiles: dict[str, ProfileRules] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_locator(self) -> Source:
        if self.type is SourceType.GIT and not self.url:
            raise ValueError(f"git source '{self.name}' requires a url")
        if self.type is SourceType.LOCAL and not self.path:
            raise ValueError(f"local source '{self.name}' requires a path")
        if self.type is SourceType.GIT and self.url:
            _check_git_url(f"source '{self.name}' url", self.url)
        if self.subdir:
            _check_rel(f"source '{self.name}' subdir", self.subdir, "repo")
        return self


#: URL schemes accepted for a git source. Everything else is refused: git's ``ext::``
#: transport runs an arbitrary shell command at clone time, and source URLs can arrive
#: from a remote catalog, so the set of transports has to be closed rather than open.
_GIT_URL_SCHEMES: tuple[str, ...] = ("https://", "http://", "ssh://", "git://", "file://")


def _is_abs(p: str) -> bool:
    """True for an absolute path on *either* platform (``/x``, ``C:\\x``, ``\\\\host\\share``).

    ``Path.is_absolute()`` is platform-dependent, so a POSIX-only check would let
    ``C:/x`` through on Linux — and ``root / "C:/x"`` on Windows discards ``root``.
    """
    return PurePosixPath(p).is_absolute() or PureWindowsPath(p).is_absolute()


def _check_rel(label: str, p: str, container: str = "project") -> None:
    """Reject absolute paths and ``..`` traversal in a project-relative path template.

    Load-bearing for security, not just hygiene: these strings are joined onto the project
    root by the installers, and ``Path(root) / "/etc/passwd"`` *discards* ``root``. Values
    can originate from a remote catalog (``target_profiles``, catalog ``targets`` overlays).
    """
    if _is_abs(p) or ".." in PurePosixPath(p).parts or ".." in PureWindowsPath(p).parts:
        raise ValueError(f"{label} must be a relative path inside the {container}")


def _check_git_url(label: str, url: str) -> None:
    """Allow only known-safe git transports (plus scp-style ``user@host:path``)."""
    if url.startswith(_GIT_URL_SCHEMES):
        return
    # scp-style shorthand: user@host:path — no scheme, but a valid git remote.
    if "://" not in url and "@" in url and ":" in url.split("@", 1)[1]:
        return
    # A bare local path is a legitimate git remote too (used heavily in tests).
    if _is_abs(url) or url.startswith((".", "~")):
        return
    raise ValueError(
        f"{label} has an unsupported URL scheme: {url!r} "
        f"(allowed: {', '.join(_GIT_URL_SCHEMES)}, user@host:path, or a local path)"
    )


class GeneratorSpec(BaseModel):
    """A component that installs itself by *running its own CLI* (e.g. ``graphify install``).

    Used for tools that ship no symlinkable artifact and instead generate files at install
    time. Running third-party commands is opt-in (``agentry sync --allow-run``) — see the
    reconcile engine. ``produces`` is the contract that keeps removal safe: agentry only
    ever deletes the paths listed here.
    """

    # Commands run once before ``command`` (e.g. install the generator tool). Each an argv list.
    setup: list[list[str]] = Field(default_factory=list)
    # The generate command, as an argv list (no shell). Run from the project root.
    command: list[str]
    # Project-relative paths the command creates; agentry tracks + cleans exactly these.
    produces: list[str]

    @model_validator(mode="after")
    def _check(self) -> GeneratorSpec:
        if not self.command:
            raise ValueError("generator 'command' must be a non-empty argv list")
        if any(not c for c in self.setup):
            raise ValueError("each generator 'setup' entry must be a non-empty argv list")
        if not self.produces:
            raise ValueError(
                "generator 'produces' must list at least one path (needed for safe removal)"
            )
        for p in self.produces:
            _check_rel(f"generator produces entry '{p}'", p)
        return self


class ComponentTransform(BaseModel):
    """Opt-in per-component content transform (the copy-with-rewrite path).

    A transformed component installs as a **committed real file** whose bytes are rewritten by
    a provider, instead of a live symlink — for the cases that need content translation. Only
    single-file link types (agent/command) are supported; dirs and merge types are not.

    * ``strip-frontmatter`` — deterministic: drop a leading YAML frontmatter block. Reproducible,
      runs every sync.
    * ``agent`` — synthesize via your own agent CLI (``transform.command`` in .agentry.yml).
      Gated by ``--allow-transform`` and *write-once* (regenerate by removing the output), since
      its output isn't byte-reproducible. ``prompt`` prepends an instruction to the content.
    """

    provider: str
    prompt: str | None = None

    @model_validator(mode="after")
    def _check(self) -> ComponentTransform:
        allowed = {"strip-frontmatter", "agent"}
        if self.provider not in allowed:
            raise ValueError(f"transform provider must be one of {sorted(allowed)}")
        return self


def parse_keep(entry: str, owner: str = "component") -> tuple[str | None, str]:
    """Split a ``keep:`` entry into ``(target or None, key)``; raise on a malformed one.

    ``key`` applies to every target; ``<target>:<key>`` to one. The first ``:`` separates
    them, so a key that itself contains ``:`` must be target-qualified.
    """
    if not isinstance(entry, str) or not entry.strip() or entry != entry.strip():
        raise ValueError(f"{owner}: keep entry {entry!r} must be a non-empty key")
    target, sep, key = entry.partition(":")
    if not sep:
        return None, entry
    if not target or not key:
        raise ValueError(f"{owner}: keep entry {entry!r} must be '<key>' or '<target>:<key>'")
    return target, key


class Component(BaseModel):
    """A single installable component declared in the config."""

    source: str
    type: ComponentType
    name: str
    enabled: bool = True
    # Optional per-component override of the project-wide target list.
    targets: list[str] | None = None
    # Opt-in content transform: install as a rewritten copy instead of a live symlink.
    transform: ComponentTransform | None = None
    # Explicit artifact path within the source, relative to its (subdir-adjusted) root.
    # Bypasses convention/descriptor discovery — use when a repo *is* a skill (``path: "."``)
    # or keeps it at an arbitrary location.
    path: str | None = None
    # If set, the component self-installs by running this spec's command (GENERATE strategy)
    # instead of linking/merging an artifact. Mutually exclusive with ``path``.
    generate: GeneratorSpec | None = None
    # Merged keys the user keeps as their own (ADR-001 "keep"): agentry never writes or
    # removes them again. A bare ``key`` applies to every target; ``<target>:<key>`` to one.
    keep: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_path(self) -> Component:
        if self.path is not None and self.generate is not None:
            raise ValueError(f"{self.ref}: set either 'path' or 'generate', not both")
        if self.generate is not None and self.transform is not None:
            raise ValueError(f"{self.ref}: 'generate' and 'transform' are mutually exclusive")
        if self.path:
            _check_rel(f"{self.ref}: path", self.path)
        for entry in self.keep:
            parse_keep(entry, self.ref)
        return self

    @property
    def ref(self) -> str:
        """Stable identifier used on the CLI: ``<source>/<type>/<name>``."""
        return f"{self.source}/{self.type.value}/{self.name}"

    def kept_keys(self, target: str) -> frozenset[str]:
        """The merged keys this component keeps as the user's on ``target``."""
        out = set()
        for entry in self.keep:
            scope, key = parse_keep(entry, self.ref)
            if scope is None or scope == target:
                out.add(key)
        return frozenset(out)

    def applies_to(self, project_targets: list[str]) -> list[str]:
        """The targets this component installs into: the project's ``targets:``, narrowed to
        the component's own ``targets:`` when set (intersection — a component can only
        *restrict* where it goes, never switch a target on; that's the project's list)."""
        if self.targets is None:
            return list(project_targets)
        return [t for t in self.targets if t in project_targets]

    def inactive_targets(self, project_targets: list[str]) -> list[str]:
        """Targets this component lists that the project hasn't activated (so it skips)."""
        if self.targets is None:
            return []
        return [t for t in self.targets if t not in project_targets]


class ExpectRule(BaseModel):
    """``target_profiles[tool][type].expect`` — content rules for that type on that tool.

    Same fields as :class:`agentry.spec.FormatExpectation`. Omitting ``expect`` on a profile
    rule inherits the built-in expectation (a strategy-only override, e.g. ``copy`` on
    Windows, still gets the warnings); ``expect: {}`` drops it; ``expect: {…}`` replaces it.
    """

    model_config = ConfigDict(extra="forbid")

    # One suffix (".toml") or several ([".ts", ".js"]) the artifact file must have.
    extension: str | list[str] | None = None
    file_only: bool = False
    events: list[str] | None = None
    require: list[str] = Field(default_factory=list)
    types: dict[str, Literal["array", "object", "string", "number", "boolean"]] = Field(
        default_factory=dict
    )
    forbid: list[str] = Field(default_factory=list)
    values: dict[str, list[str]] = Field(default_factory=dict)
    reject: dict[str, list[str]] = Field(default_factory=dict)
    reject_hint: str = ""
    expects: str = ""
    # "warn" (install as-is, the default) or "skip" (don't install on mismatch).
    on_mismatch: Literal["warn", "skip"] = "warn"
    skip_message: str = ""
    skip_message_fallback: str = ""


class ProfileRule(BaseModel):
    """One ``target_profiles[tool][type]`` rule: where/how a type installs."""

    strategy: Strategy
    dest: str | None = None  # link / link+merge: destination path template ({name})
    file: str | None = None  # merge / link+merge: target config file
    pointer: str | None = None  # merge / link+merge: top-level JSON key
    # link+merge only: rewrite a command-path prefix in the merged fragment so the
    # symlinked scripts resolve (e.g. "${CLAUDE_PLUGIN_ROOT}/hooks" ->
    # "${CLAUDE_PROJECT_DIR}/.claude/hooks/{name}"). Both optional; {name} expands.
    rewrite_from: str | None = None
    rewrite_to: str | None = None
    # link+merge only: what to link. "artifact" (default) links the component's script dir
    # (the artifact, or its parent for a file); "source_root" links the whole source — a
    # Claude plugin's root, so ${CLAUDE_PLUGIN_ROOT} paths in inline plugin.json hooks
    # resolve under the link (ADR-002 §3).
    link_from: Literal["artifact", "source_root"] = "artifact"
    # merge / link+merge only: top-level key/value pairs the tool itself writes into `file`
    # (e.g. {"$schema": "https://opencode.ai/config.json"}); the #45 empty-file check ignores
    # them on an exact value match. Omitted ⇒ inherit the built-in's for the same file.
    # Honored only in the project's target_profiles; a source's profiles can't set it.
    tool_keys: dict[str, str | int | float | bool | None] = Field(default_factory=dict)
    # Optional content expectations for this type on this tool (see ExpectRule).
    expect: ExpectRule | None = None
    # How the tool identifies this type when it isn't by path (ADR-003):
    # "frontmatter:name" sets it; an explicit null clears it; leaving the key out inherits.
    identity: Literal["frontmatter:name"] | None = None

    @model_validator(mode="after")
    def _check(self) -> ProfileRule:
        if self.strategy in (Strategy.LINK, Strategy.COPY) and not self.dest:
            raise ValueError(f"{self.strategy.value} profile rule requires 'dest'")
        if self.strategy is Strategy.MERGE and not (self.file and self.pointer):
            raise ValueError("merge profile rule requires 'file' and 'pointer'")
        if self.strategy is Strategy.LINK_MERGE and not (self.dest and self.file and self.pointer):
            raise ValueError("link+merge profile rule requires 'dest', 'file' and 'pointer'")
        if "tool_keys" in self.model_fields_set and self.strategy not in (
            Strategy.MERGE,
            Strategy.LINK_MERGE,
        ):
            raise ValueError(
                f"'tool_keys' only applies to merge and link+merge profile rules, "
                f"not {self.strategy.value}"
            )
        if (self.rewrite_from is None) != (self.rewrite_to is None):
            raise ValueError("'rewrite_from' and 'rewrite_to' must be set together")
        # A plain merge, link or copy can leave a component out whole; a link+merge (whose
        # link and merge must stay together) can only warn.
        if self.expect is not None and self.expect.on_mismatch == "skip":
            if self.strategy is Strategy.LINK_MERGE:
                raise ValueError(
                    "expect.on_mismatch 'skip' needs strategy 'merge', 'link' or 'copy', not "
                    "'link+merge' — use 'warn'"
                )
            # On link/copy only the artifact's path checks run, so without one the skip
            # could never fire.
            if self.strategy in (Strategy.LINK, Strategy.COPY) and not (
                self.expect.extension or self.expect.file_only
            ):
                raise ValueError(
                    f"expect.on_mismatch 'skip' on a {self.strategy.value} rule needs a path "
                    f"check ('extension' or 'file_only') — use 'warn'"
                )
        # These two are joined onto the project root by the installers, and they can come
        # from a remote catalog overlay — so they get the same treatment as Component.path.
        if self.dest:
            _check_rel("profile rule 'dest'", self.dest)
        if self.file:
            _check_rel("profile rule 'file'", self.file)
        return self


def _check_profile_types(rules: dict[ComponentType, ProfileRule]) -> dict:
    """Per-type checks a lone :class:`ProfileRule` can't make (it doesn't know its type)."""
    for ctype, rule in rules.items():
        if (
            ctype in MERGE_TYPES
            and rule.strategy in (Strategy.LINK, Strategy.COPY)
            and rule.expect is not None
            and rule.expect.on_mismatch == "skip"
        ):
            # A merge type's content is never checked on link/copy, so it couldn't skip.
            raise ValueError(
                f"expect.on_mismatch 'skip' on a {ctype.value} rule needs strategy 'merge', "
                f"not '{rule.strategy.value}' — use 'warn'"
            )
    return rules


#: ``{type: rule}`` for one target, with the per-type checks applied.
ProfileRules = Annotated[dict[ComponentType, ProfileRule], AfterValidator(_check_profile_types)]


class Registry(BaseModel):
    """A catalog the project consults: a local file path or an http(s) URL.

    The catalog (``repositories.json``) maps a bare repo name to its source + curated
    components, so ``agentry add <name>`` can resolve everything without the user knowing the
    repo URL or path/generate flags. The local-file and hosted-server forms are
    interchangeable (same JSON contract).
    """

    name: str
    location: str  # local path (relative to project root or absolute) or http(s) URL


class TransformConfig(BaseModel):
    """How the AI-agent transform provider runs (opt-in; used by ``agentry emit ... --agent``).

    ``command`` is an argv list for *your own* agent CLI (e.g. ``["claude", "-p"]`` or
    ``["codex", "exec"]``); agentry feeds the prompt on **stdin** and reads the result from
    stdout. agentry embeds no model or key — it orchestrates the CLI you already trust.
    """

    command: list[str] = Field(default_factory=list)


class EngineProfile(BaseModel):
    """``engine_profiles[<engine>]`` — how ``agentry playbook`` runs an agent CLI headless.

    ``command`` is an argv list; the prompt is written to its **stdin**. Overrides the
    built-in entry of the same name (see ``agentry.playbook.engines.BUILTIN_ENGINES``).
    """

    command: list[str] = Field(default_factory=list)


class HashingConfig(BaseModel):
    """How local sources are content-hashed for the lockfile.

    ``normalize_line_endings`` (default ``True``) hashes a canonical, OS-independent form of
    text files — CRLF/CR collapsed to LF before hashing — so the same content yields the same
    ``sha256:`` on Windows and Unix and ``agentry sync --frozen`` doesn't report phantom drift from
    a checkout's autocrlf. Binary files (any that aren't valid UTF-8) are always hashed raw.
    Set to ``False`` to restore exact byte-for-byte hashing when line-ending fidelity matters.
    """

    normalize_line_endings: bool = True


class Config(BaseModel):
    """The full ``.agentry.yml`` document."""

    version: int = 1
    targets: list[str] = Field(default_factory=lambda: [Target.CLAUDE])
    sources: list[Source] = Field(default_factory=list)
    components: list[Component] = Field(default_factory=list)
    # Repository catalogs (``repositories.json``): named source repos resolved whole or
    # narrowed to selected components at ``agentry add`` time.
    repositories: list[Registry] = Field(default_factory=list)
    # Override built-in target maps or define entirely new tools (data-driven).
    target_profiles: dict[str, ProfileRules] = Field(default_factory=dict)
    # AI-agent transform provider (opt-in): how ``agentry emit ... --agent`` invokes your agent CLI.
    transform: TransformConfig | None = None
    # How `agentry playbook` invokes each engine's CLI for prompt steps (data-driven).
    engine_profiles: dict[str, EngineProfile] = Field(default_factory=dict)
    # OS-independent content hashing for local sources (line-ending normalization).
    hashing: HashingConfig = Field(default_factory=HashingConfig)

    def source(self, name: str) -> Source | None:
        return next((s for s in self.sources if s.name == name), None)

    def find_component(self, ref: str) -> Component | None:
        return next((c for c in self.components if c.ref == ref), None)

    def active_targets(self) -> set[str]:
        """The targets agentry installs into: the project's ``targets:`` (the switch).

        A component's ``targets:`` only narrows within these — see
        :meth:`Component.applies_to` and :meth:`referenced_targets`.
        """
        return set(self.targets)

    def referenced_targets(self) -> set[str]:
        """Every target named anywhere — project or component ``targets:``. Used only to
        check resolvability, so a typo in a component's list is still fatal."""
        named = set(self.targets)
        for c in self.components:
            if c.targets:
                named.update(c.targets)
        return named


# -- source descriptor (optional, lives in the source repo) ---------------


class Dependency(BaseModel):
    """One entry under a provides-entry's ``requires`` — a component this one needs.

    The dependency points at another component (``type`` + ``name``) that lives either
    in an already-configured source (``source``) or in an arbitrary git repo (``url``).
    A ``url`` dependency is resolved transitively into a synthesized source recorded in
    the lockfile only — it never touches ``.agentry.yml``. ``ref`` pins the version.

    ``subdir`` selects where in the repo the dependency lives. With a ``url`` it is the
    subdir of that remote repo; with the same source (neither ``source`` nor ``url`` set)
    or a named ``source``, a ``subdir`` that differs from the base resolves a **sibling
    path of the same repo** — the common monorepo layout where ``packages/app`` requires
    ``packages/lib`` (lock-only synthesized source, see ``deps._sibling_source``).
    """

    type: ComponentType
    name: str
    # Where the dependency lives. With neither set it defaults to the *same source* as the
    # component that declares it (the common case: a skill needing a sibling skill).
    source: str | None = None  # logical name of an existing configured source
    url: str | None = None  # git repo for a transitive (lock-only) source
    ref: str | None = None  # requested version (branch/tag/commit) — git deps only
    subdir: str | None = None  # subdir within the dep's repo (monorepo support)

    @model_validator(mode="after")
    def _check(self) -> Dependency:
        if self.source and self.url:
            raise ValueError("dependency cannot set both 'source' and 'url' — choose one")
        if self.subdir and (self.subdir.startswith("/") or ".." in Path(self.subdir).parts):
            raise ValueError("dependency subdir must be a relative path inside the repo")
        return self


class ProvidesEntry(BaseModel):
    """One entry under ``provides[<type>]`` in a source's ``agentry.yaml``."""

    name: str | None = None
    path: str | None = None  # explicit file/dir, relative to source root
    glob: str | None = None  # glob of matches, relative to source root
    requires: list[Dependency] = Field(default_factory=list)  # components this one needs

    @model_validator(mode="after")
    def _check(self) -> ProvidesEntry:
        if not self.path and not self.glob:
            raise ValueError("provides entry requires 'path' or 'glob'")
        if self.path and not self.name:
            # name may be derived from the path's final component if omitted
            pass
        return self


class SourceDescriptor(BaseModel):
    """``<source-repo>/agentry.yaml`` — a source self-describing its components."""

    version: int = 1
    provides: dict[ComponentType, list[ProvidesEntry]] = Field(default_factory=dict)


# -- repository catalog (served by a file or a future hosted server) ------


class RegistrySource(BaseModel):
    """Where a catalog-listed repo comes from (a git repo or a local dir)."""

    type: SourceType = SourceType.GIT
    url: str | None = None
    path: str | None = None
    ref: str = "main"
    subdir: str | None = None
    #: The ref is a marketplace ``sha`` pin (recorded as the source's ``pinned_by``).
    pinned: bool = False
    #: No ref was given (a marketplace entry without ``ref``/``sha``): ``agentry add`` looks
    #: up the repo's default branch, falling back to ``ref``.
    default_branch: bool = False
    #: Install overrides the added source carries as its ``profiles`` (see ``Source``).
    profiles: dict[str, ProfileRules] = Field(default_factory=dict)
    #: The Claude marketplace plugin this source is (its ``name``), for add-time naming.
    plugin: str | None = None

    @model_validator(mode="after")
    def _check(self) -> RegistrySource:
        if self.type is SourceType.GIT and not self.url:
            raise ValueError("registry source of type 'git' requires a url")
        if self.type is SourceType.LOCAL and not self.path:
            raise ValueError("registry source of type 'local' requires a path")
        return self


class ExposeEntry(BaseModel):
    """One curated component a repository entry surfaces.

    The install *strategy* is derived from ``type`` by the engine (link for file types,
    merge for mcp/hook) — so an MCP rides in with no special handling. ``path``/``generate``
    cover the cases discovery can't infer (a repo whose root *is* the artifact, or a
    self-installing tool).
    """

    type: ComponentType
    name: str
    path: str | None = None  # explicit artifact path within the source (e.g. ".")
    generate: GeneratorSpec | None = None

    @model_validator(mode="after")
    def _check(self) -> ExposeEntry:
        if self.path is not None and self.generate is not None:
            raise ValueError(f"expose '{self.name}': set either 'path' or 'generate', not both")
        return self


class RepositoryEntry(BaseModel):
    """One entry under ``repositories`` — a curated source repo.

    With ``expose`` omitted the whole repo is installed (every component discovery finds);
    with it present, only the listed components are enabled.
    """

    # ``copy`` in JSON; the attribute is renamed to avoid shadowing ``BaseModel.copy``.
    model_config = ConfigDict(populate_by_name=True)

    summary: str | None = None
    source: RegistrySource
    expose: list[ExposeEntry] | None = None
    # Install file/dir components by *copying* (self-contained, committable) instead of the
    # default *symlink*. Opt-in per repo; link stays the built-in default. Resolved into
    # concrete copy profile rules at ``agentry add`` time (see registry.build_install_profiles).
    copy_install: bool = Field(default=False, alias="copy")
    # Nest command + agent installs under a ``<repo>/`` subfolder so Claude Code namespaces
    # the slash commands (``.claude/commands/<repo>/adr.md`` -> ``/<repo>:adr``). Skills are
    # left flat (Claude only discovers ``.claude/skills/<name>/SKILL.md``).
    namespaced: bool = True
    # Per-repo target-profile overrides merged into the project's config on ``agentry add``.
    # Lets a plugin repo declare how its hooks/mcp install (e.g. a claude hook link+merge
    # rewriting ${CLAUDE_PLUGIN_ROOT}) so the curated install works without manual config.
    target_profiles: dict[str, ProfileRules] = Field(default_factory=dict)


class PlaybookCatalogEntry(BaseModel):
    """One entry under ``playbooks`` — a published example playbook.

    Listing only: the visual playbook builder searches these and loads ``url``; the CLI
    does not fetch or run playbooks from a catalog (reserved in playbook spec v1.0.0 §12).
    """

    summary: str | None = None
    url: str  # where the playbook YAML is served (raw bytes, CORS-readable for the builder)
    spec: str | None = None  # playbook spec version the file was written against
    engines: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class RepositoryIndex(BaseModel):
    """A repository catalog — the JSON contract a catalog file or hosted server serves."""

    version: int = 1
    repositories: dict[str, RepositoryEntry] = Field(default_factory=dict)
    # Example playbooks, keyed by name. Older agentry versions ignore the key.
    playbooks: dict[str, PlaybookCatalogEntry] = Field(default_factory=dict)
    # Shareable *driver overlays*, keyed by target name: how some agent installs each
    # component type. Installing one (``agentry target add <name>``) merges it into the
    # project's ``target_profiles``, making an otherwise-undefined target resolvable —
    # the community-driver layer. Same shape as ``Config.target_profiles[<target>]``.
    targets: dict[str, ProfileRules] = Field(default_factory=dict)


# -- lock -----------------------------------------------------------------


class LockEntry(BaseModel):
    """Resolved, pinned state of one source."""

    name: str
    type: SourceType
    url: str | None = None
    path: str | None = None
    ref: str | None = None  # the requested ref (git only)
    resolved: str  # exact commit SHA (git) or content hash (local)
    # True when this source was pulled in transitively (a dependency's ``url``), not
    # declared in .agentry.yml. Such entries live in the lock only.
    synthesized: bool = False
    # Per-source consent for running code at install (generators). Pinned to ``resolved``:
    # if the source's SHA changes, trust is dropped and must be re-confirmed. Set by
    # ``agentry trust`` or the interactive prompt in ``agentry sync``.
    trusted: bool = False


class Lock(BaseModel):
    """The full ``.agentry.lock`` document."""

    version: int = 1
    sources: list[LockEntry] = Field(default_factory=list)

    def entry(self, name: str) -> LockEntry | None:
        return next((e for e in self.sources if e.name == name), None)


# -- manifest -------------------------------------------------------------


class InstalledLink(BaseModel):
    """A symlink agentry created (link strategy)."""

    component: str  # component ref
    target: str
    path: str  # the symlink path, relative to project root


class InstalledCopy(BaseModel):
    """A file/dir agentry copied into a target dir (copy strategy)."""

    component: str  # component ref
    target: str
    path: str  # the copied path, relative to project root


#: Current manifest schema version (see :class:`Manifest`).
MANIFEST_VERSION = 2


class OwnedEntry(BaseModel):
    """Proof of what agentry wrote under one merged key (ADR-001, manifest v2).

    Ownership is proven by content, not by name: agentry may only update or remove a key
    whose on-disk value still has the ``fingerprint`` it recorded. ``preexisting`` marks an
    identical entry the user already had — it satisfies the component, but agentry never
    removes it. The array-mode fields (``items``, ``created_key``) are reserved for
    event-keyed hook arrays and unused by named mode.
    """

    mode: Literal["named", "array"] = "named"
    fingerprint: str | None = None  # named: fp of the value agentry wrote
    preexisting: bool = False  # named: identical user entry; never removed
    kept: bool = False  # named, with preexisting: became the user's via the component's keep:
    # array: one slot per desired element, in fragment order — the fp of the element this
    # record claims, or None when the slot is satisfied by the user's identical element.
    items: list[str | None] = Field(default_factory=list)
    # array: for a None slot, the fp of the user's element that satisfies it (so an upstream
    # change is reported instead of appending a second copy). Empty when there are none.
    user_items: list[str | None] = Field(default_factory=list)
    created_key: bool = False  # array: agentry created the event key itself


class InstalledMerge(BaseModel):
    """Config keys agentry injected (merge strategy)."""

    component: str  # component ref
    target: str
    file: str  # config file path, relative to project root
    pointer: str  # top-level JSON key the entry lives under (e.g. "mcpServers")
    keys: list[str]  # keys agentry owns under that pointer
    # Per-key ownership proof (manifest v2). Empty ⇒ a legacy v1 record, migrated on load.
    entries: dict[str, OwnedEntry] = Field(default_factory=dict)


class InstalledGenerated(BaseModel):
    """Files a generator command produced (generate strategy), tracked for safe removal."""

    component: str  # component ref
    target: str
    paths: list[str]  # project-relative paths agentry owns and will delete on removal
    # The spec that last ran, so an edited spec (``add <ref> --generate-command …``) re-runs
    # and re-records ``paths``. Absent in older manifests ⇒ backfilled, nothing re-runs.
    # Additive: still version 2.
    spec: GeneratorSpec | None = None


class InstalledLinkMerge(BaseModel):
    """A symlinked script dir + merged config keys agentry installed (link+merge strategy)."""

    component: str  # component ref
    target: str
    link_path: str  # the symlink path, relative to project root
    file: str  # config file path, relative to project root
    pointer: str  # top-level JSON key the entries live under
    keys: list[str]  # keys agentry owns under that pointer
    entries: dict[str, OwnedEntry] = Field(default_factory=dict)  # see InstalledMerge


class InstalledTransform(BaseModel):
    """A rewritten copy agentry materialized via a content transform (transform strategy)."""

    component: str  # component ref
    target: str
    path: str  # the written path, relative to project root


class CreatedPointer(BaseModel):
    """A top-level config key (``pointer``) that agentry's merge created in ``file`` (#100)."""

    file: str
    pointer: str


class Manifest(BaseModel):
    """Record of everything agentry installed on disk (``.agentry/.manifest.json``)."""

    # 2 = merge records carry per-key ``entries`` (ADR-001). v1 files load unchanged.
    version: int = MANIFEST_VERSION
    links: list[InstalledLink] = Field(default_factory=list)
    copies: list[InstalledCopy] = Field(default_factory=list)
    merges: list[InstalledMerge] = Field(default_factory=list)
    generated: list[InstalledGenerated] = Field(default_factory=list)
    link_merges: list[InstalledLinkMerge] = Field(default_factory=list)
    transforms: list[InstalledTransform] = Field(default_factory=list)
    # Config files agentry's own merge created, and the folders it created for them
    # (project-relative). Only these are ever deleted, once back to agentry's empty skeleton
    # (#45). Absent in older manifests ⇒ nothing is deleted. Additive: still version 2.
    created_files: list[str] = Field(default_factory=list)
    created_dirs: list[str] = Field(default_factory=list)
    # Pointer keys (e.g. ``mcpServers``) agentry's merge created, per file (#100). Only these
    # are dropped once empty; a pointer the user made stays, even as ``{}``. Absent ⇒ kept.
    created_pointers: list[CreatedPointer] = Field(default_factory=list)


Source.model_rebuild()  # ``profiles`` refers to ProfileRule, defined after Source
