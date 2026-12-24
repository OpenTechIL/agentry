"""The agentry command-line interface.

Installed as ``agentry`` (canonical) plus the short aliases ``agy`` and ``agyx``.
See :mod:`agentry.progname` for why user-facing hints interpolate the invoked name.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape
from rich.prompt import Prompt
from rich.table import Table
from rich.tree import Tree

from . import __version__, deps, discovery, plugin_manifest
from .config import DEFAULT_CATALOG_NAME, DEFAULT_CATALOG_URL, LOCK_NAME, ConfigStore
from .deps import DependencyError
from .drivers import BUILTIN_DRIVERS
from .lockfile import load_lock, save_lock
from .models import (
    MERGE_TYPES,
    TYPE_EXT,
    Component,
    ComponentType,
    Config,
    GeneratorSpec,
    ProfileRule,
    RepositoryEntry,
    Source,
    SourceType,
    Target,
    parse_keep,
)
from .naming import closest, repo_basename
from .playbook.runner import Prepared, RenderedStep, StepResult
from .progname import CANONICAL, prog
from .reconcile import FormatSkip, SyncResult, status, sync
from .resolver import ResolveError, effective_root, resolve
from .targets import (
    BUILTIN_TARGETS,
    UnresolvedTargetError,
    check_targets,
    is_builtin,
    resolve_targets,
    suggest_target,
)

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="agentry — a dependency manager for AI coding agents.",
)
source_app = typer.Typer(
    no_args_is_help=True, help="Manage component sources (git repos / local dirs)."
)
app.add_typer(source_app, name="source")
catalog_app = typer.Typer(
    no_args_is_help=True, help="Manage catalogs (curated repository indexes)."
)
app.add_typer(catalog_app, name="catalog")
target_app = typer.Typer(
    no_args_is_help=True, help="Manage target driver overlays (how agents install)."
)
app.add_typer(target_app, name="target")
import_app = typer.Typer(
    no_args_is_help=True, help="Import a project from another agent package manager."
)
app.add_typer(import_app, name="import")
emit_app = typer.Typer(
    no_args_is_help=True, help="Emit composed, portable artifacts (e.g. AGENTS.md)."
)
app.add_typer(emit_app, name="emit")

# emoji=False: user-supplied names (keys, refs, paths) must print verbatim — with emoji on,
# Rich turns e.g. a keep entry "a:b:c" into "a🅱c". agentry never prints emoji codes itself.
console = Console(emoji=False)
err = Console(stderr=True, emoji=False)


def _e(value: object) -> str:
    """Escape interpolated text for Rich markup, so names/paths/errors print verbatim.

    Any value that reaches a ``print``/``Tree``/``Table`` cell can contain ``[`` (a ref, a
    path, an exception message); unescaped, Rich would read it as markup and drop or
    restyle it. Our own ``[red]…[/red]`` tags stay outside the escaped values.
    """
    return escape(str(value))


#: Built-in driver names in a stable, canonical order (registration order in drivers/__init__.py).
_BUILTIN_TARGET_ORDER: list[str] = list(BUILTIN_DRIVERS)


# -- program name / alias collision --------------------------------------

#: Set to any value to silence the shadowed-`agy` notice (CI, scripted use, dotfiles).
NO_COLLISION_WARN_ENV = "AGENTRY_NO_COLLISION_WARN"


def _shadowed_agy() -> str | None:
    """Path of the `agy` that PATH resolves to, when it is *not* this agentry.

    ``agy`` is also the command for Google's Antigravity CLI, so on many machines both
    tools claim the name and whichever comes first on PATH silently wins. Returns the
    conflicting path, or ``None`` when there is no ambiguity to report.
    """
    if Path(sys.argv[0]).stem != "agy":
        return None  # invoked as `agentry`/`agyx` — no ambiguity to warn about
    found = shutil.which("agy")
    if not found:
        return None
    try:
        # Compare directories, not files: our three names are separate wrapper scripts
        # sitting in the same bin dir, so file identity would flag every normal install.
        if Path(found).resolve().parent == Path(sys.argv[0]).resolve().parent:
            return None
    except OSError:
        return None
    return found


def _warn_if_shadowed() -> None:
    """Print a one-line notice when `agy` on PATH is some other tool. Never fails."""
    if os.environ.get(NO_COLLISION_WARN_ENV):
        return
    try:
        other = _shadowed_agy()
    except Exception:  # noqa: BLE001 — a cosmetic notice must never break a command
        return
    if other is None or not err.is_terminal:
        return
    err.print(
        f"[yellow]note:[/yellow] `agy` on your PATH is [dim]{_e(other)}[/dim], not this one. "
        f"Use [cyan]{_e(CANONICAL)}[/cyan] or [cyan]agyx[/cyan] to be unambiguous."
    )


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"agentry {_e(__version__)}")
        raise typer.Exit()


@app.callback()
def main(
    _version: bool = typer.Option(
        False,
        "--version",
        "-V",
        help="Print the agentry version and exit.",
        callback=_version_callback,
        is_eager=True,
    ),
) -> None:
    """agentry — a dependency manager for AI coding agents."""
    _warn_if_shadowed()


# -- helpers -------------------------------------------------------------


def _root() -> Path:
    return Path.cwd()


def _load() -> ConfigStore:
    try:
        return ConfigStore.load(_root())
    except FileNotFoundError as exc:
        err.print(f"[red]{_e(exc)}[/red]")
        raise typer.Exit(1)


def _parse_targets(values: list[str] | None) -> list[str]:
    out: list[str] = []
    for v in values or []:
        name = v.strip()
        if not name:
            continue
        if not is_builtin(name):
            err.print(
                f"  [yellow]! '{_e(name)}' is a custom target — define it under "
                f"target_profiles in .agentry.yml (built-ins: {_e(', '.join(sorted(BUILTIN_TARGETS)))}).[/yellow]"
            )
        out.append(name)
    return out


def _parse_ref(ref: str) -> tuple[str, ComponentType, str]:
    parts = ref.split("/")
    if len(parts) != 3:
        err.print(f"[red]Invalid component ref '{_e(ref)}'. Expected <source>/<type>/<name>.[/red]")
        raise typer.Exit(1)
    source, ctype_raw, name = parts
    try:
        ctype = ComponentType(ctype_raw)
    except ValueError:
        err.print(
            f"[red]Unknown type '{_e(ctype_raw)}'. Choose from: {_e(', '.join(t.value for t in ComponentType))}[/red]"
        )
        raise typer.Exit(1)
    return source, ctype, name


def _parse_types(values: list[str] | None) -> list[ComponentType]:
    """Validate ``--type`` values against :class:`ComponentType` (skill/agent/command/hook/mcp…)."""
    out: list[ComponentType] = []
    for v in values or []:
        try:
            out.append(ComponentType(v.strip()))
        except ValueError:
            err.print(
                f"[red]Unknown type '{_e(v)}'. Choose from: {_e(', '.join(t.value for t in ComponentType))}[/red]"
            )
            raise typer.Exit(1)
    return out


def _print_unified_diff(before: str, after: str, label: str) -> None:
    """Show a colored unified diff of a proposed file write (preview before confirm)."""
    import difflib

    diff = difflib.unified_diff(
        before.splitlines(),
        after.splitlines(),
        f"{label} (current)",
        f"{label} (proposed)",
        lineterm="",
    )
    any_line = False
    for line in diff:
        any_line = True
        if line.startswith("+") and not line.startswith("+++"):
            console.print(f"[green]{_e(line)}[/green]")
        elif line.startswith("-") and not line.startswith("---"):
            console.print(f"[red]{_e(line)}[/red]")
        elif line.startswith("@@"):
            console.print(f"[cyan]{_e(line)}[/cyan]")
        else:
            console.print(f"[dim]{_e(line)}[/dim]")
    if not any_line:
        console.print("[dim](no changes)[/dim]")


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


#: Summary line per collapsible warning kind (see ``SyncResult.summarized``). A kind is
#: summarized only when it occurs at least ``_SUMMARY_MIN`` times; fewer print in full.
_SUMMARY_MIN = 2


def _summary_count(kind: str, msgs: list[str]) -> int:
    """How many things a summary line counts. Format warnings are one per (component,
    target), but the line says "{N} components", so count distinct components."""
    if kind == "format":
        return len({m.split(": may not work in ", 1)[0] for m in msgs})
    if kind == "plugin":  # one line per unsupported key; the summary counts sources
        return len({m.split(": plugin.json ", 1)[0] for m in msgs})
    return len(msgs)


def _summary_line(kind: str, n: int) -> str:
    if kind == "format":
        return (
            f"{_plural(n, 'component', 'components')} may not work on their target "
            f"(format mismatch) — run `{prog()} doctor` for the list"
        )
    if kind == "kept":
        return (
            f"{_plural(n, 'key in keep: has', 'keys in keep: have')} no entry on one or more "
            f"targets and {'was' if n == 1 else 'were'} not installed — run `{prog()} doctor` "
            "for the list"
        )
    if kind == "inactive":
        return (
            f"{_plural(n, 'component target', 'component targets')} "
            f"{'isn' if n == 1 else 'aren'}'t active in this project and "
            f"{'was' if n == 1 else 'were'} skipped — run `{prog()} doctor` for the list"
        )
    if kind == "plugin":
        return (
            f"{_plural(n, 'plugin source uses', 'plugin sources use')} features agentry "
            "doesn't install — run with --verbose for the list"
        )
    if kind == "unsupported":
        return (
            f"{_plural(n, 'component', 'components')} skipped on targets that don't support "
            f"their type — run with `--verbose` for the list (expected; see "
            f"`{prog()} target drivers`)"
        )
    verb = "differs" if n == 1 else "differ"
    kept = "was" if n == 1 else "were"
    return (
        f"{_plural(n, 'merged entry', 'merged entries')} {verb} from their source and {kept} "
        f"kept as-is — run `{prog()} doctor` for the list"
    )


def _skip_summary_line(skip: FormatSkip) -> str:
    """The short form of one format-skip warning, shown when several are folded."""
    return (
        f"{skip.ref}: skipped on {skip.target} — {skip.reason}. "
        f"Run `{prog()} doctor` (or sync with --verbose) for the fix"
    )


def _print_result(res: SyncResult, *, verbose: bool = False) -> None:
    for name, sha in res.resolved.items():
        console.print(f"  [dim]resolved[/dim] {_e(name)} → [cyan]{_e(sha[:12])}[/cyan]")
    for item in res.created:
        console.print(f"  [green]+ {_e(item)}[/green]")
    for item in res.updated:
        console.print(f"  [yellow]~ {_e(item)}[/yellow]")
    for item in res.removed:
        console.print(f"  [red]- {_e(item)}[/red]")
    # Repetitive kinds collapse to one line unless --verbose; everything else prints in
    # full. soft_wrap keeps each warning on one line in logs, so it stays greppable.
    hidden: Counter[str] = Counter()
    summaries: list[str] = []
    if not verbose:
        for line, msgs in res.grouped:  # one line per plugin pair's collisions
            hidden.update({m: res.warnings.count(m) for m in msgs})
            summaries.append(line)
        if len(res.format_skips) >= _SUMMARY_MIN:  # one short line per skipped pair
            for skip in res.format_skips:
                hidden[skip.message] += 1
                summaries.append(_skip_summary_line(skip))
        for kind, msgs in res.summarized.items():
            n = _summary_count(kind, msgs)
            # plugin lines collapse per source: one source's keys still print in full
            if (n if kind == "plugin" else len(msgs)) >= _SUMMARY_MIN:
                hidden.update(msgs)
                summaries.append(_summary_line(kind, n))
    for w in res.warnings:
        if hidden[w] > 0:
            hidden[w] -= 1
            continue
        err.print(f"  [yellow]! {escape(w)}[/yellow]", soft_wrap=True)
    for line in summaries:
        err.print(f"  [yellow]! {_e(line)}[/yellow]", soft_wrap=True)
    if res.gitignore_changed:
        console.print("  [dim]added .agentry/ to .gitignore[/dim]")
    if not (res.created or res.updated or res.removed):
        console.print("  [dim]already up to date[/dim]")


def _add_from_catalog(
    repo: str,
    names: list[str],
    *,
    types: list[ComponentType],
    allow_run: bool,
    verbose: bool = False,
    catalog: str | None = None,
    source_name: str | None = None,
) -> None:
    """Resolve a repo name via the configured catalogs and install all/selected components.

    ``names`` (from a ``<repo>@a,b`` ref) and ``types`` (from ``--type``) narrow what is
    installed; with neither, a TTY gets an interactive picker and a non-TTY installs everything.
    ``catalog`` restricts the lookup (``<catalog>/<repo>``); ``source_name`` (``--name``)
    names the source instead of the repo name.
    """
    from . import discovery
    from . import registry as reg
    from .resolver import ResolveError, effective_root, resolve

    store = _load()
    config = store.parsed()
    try:
        match = (
            reg.find_repo(_root(), config, repo, catalog_name=catalog)
            if config.repositories
            else None
        )
    except reg.RegistryError as exc:
        err.print(f"[red]{_e(exc)}[/red]")
        raise typer.Exit(1)
    if match is None:
        if catalog:
            err.print(f"[red]Catalog '{_e(catalog)}' doesn't list '{_e(repo)}'.[/red]")
        else:
            err.print(
                f"[red]No catalog lists '{_e(repo)}'.[/red]\n"
                f"Add one with `{prog()} catalog add <name> <file-or-url>`, or use the full "
                "<source>/<type>/<name> form."
            )
        raise typer.Exit(1)

    registry, _, entry = match
    name = source_name or _source_name_for(repo, entry)
    for w in reg.catalog_warnings(_root(), registry, repo):
        err.print(f"  [yellow]! {_e(w)}[/yellow]", soft_wrap=True)
    src = _catalog_source(name, entry, registry.name)
    existing = config.source(name)
    if existing is None:
        store.add_source(src)
    elif not _same_source(existing, src):
        if _moves_marketplace_pin(existing, src):
            store.set_source_ref(name, src.ref, pinned_by=src.pinned_by)
            console.print(f"  {_e(name)}: {_e(existing.ref[:7])} → {_e(src.ref[:7])}")
        else:
            err.print(
                f"[red]A different source named '{_e(name)}' already exists; rename or remove "
                f"it first, or add this one under another name with `--name`.[/red]"
            )
            raise typer.Exit(1)

    # Resolve into the store so we can discover what the repo provides.
    try:
        resolve(_root(), src, pinned=None)
    except ResolveError as exc:
        err.print(f"[red]{_e(exc)}[/red]")
        raise typer.Exit(1)

    # The repo's available components: the curated `expose` set if present (it also carries
    # path/generate for artifacts discovery can't infer), else everything discovery finds.
    if entry.expose:
        available = [
            Component(source=name, type=e.type, name=e.name, path=e.path, generate=e.generate)
            for e in entry.expose
        ]
    else:
        # Drop per-harness merge variants (e.g. hooks-cursor.json) for harnesses that
        # aren't active targets, so a claude-only install doesn't record foreign-harness
        # fragments it would never use. reconcile skips them regardless; this is hygiene.
        active = set(config.active_targets())
        available = [
            Component(source=name, type=d.type, name=d.name)
            for d in discovery.discover(effective_root(_root(), src))
            if d.harness is None or d.harness in active
        ]
    available = _installable(store, src, available, name)

    if names or types:
        comps = _select_components(name, available, names, types)
    elif _interactive():
        comps = _interactive_pick(available, repo)
    else:
        comps = available
    if not comps:
        console.print("[dim]Nothing selected.[/dim]")
        raise typer.Exit(0)

    for comp in comps:
        if store.parsed().find_component(comp.ref) is None:
            store.add_component(comp)
    profiles = reg.build_install_profiles(entry, name, comps, config.targets)  # config order
    if profiles and store.merge_target_profiles(profiles):
        console.print(
            "  [dim]added target_profiles from catalog (install overrides for this repo)[/dim]"
        )
    _save_validated(store)
    _do_sync(allow_run=allow_run, verbose=verbose)
    _report_added(name, comps)


def _report_added(name: str, comps: list[Component]) -> None:
    """The closing line of a catalog add (after its sync)."""
    blocked = _all_blocked(comps)
    if blocked:
        # PM: every component refused by an existing entry (W1/W1-name/W5/W5-name/W5-path).
        # Still added (the user may free the entry later) — but never a plain "Added".
        console.print(
            f"[yellow]Added {_e(name)}, but nothing from it is installed yet — {_e(blocked)} "
            f"component(s) blocked by existing entries (see warnings above, or "
            f"`{prog()} status`).[/yellow]",
            soft_wrap=True,
        )
        return
    console.print(
        f"[green]Added[/green] {_e(name)} [dim]({_e(len(comps))} component(s) from catalog)[/dim]"
    )


def _all_blocked(comps: list[Component]) -> int:
    """How many of ``comps`` are blocked by existing entries, when *none* of them installed
    anywhere (0 otherwise): every status row of theirs is ``missing``."""
    try:
        rows, _ = status(_root())
    except (ResolveError, DependencyError):
        return 0
    refs = {c.ref for c in comps}
    mine = [r for r in rows if r.ref in refs]
    if not mine or any(r.state.startswith("ok") for r in mine):
        return 0
    return len({r.ref for r in mine})


def _source_name_for(repo: str, entry: RepositoryEntry) -> str:
    """The source name for a catalog entry: its name, made path-safe for a marketplace
    plugin whose name isn't (it names a store dir and the claude command dir)."""
    from .marketplace import is_safe_segment

    if entry.source.plugin is None or is_safe_segment(repo):
        return repo
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", repo).strip("-.")
    locator = entry.source.url or entry.source.path or ""
    return slug if is_safe_segment(slug) else repo_basename(locator, fallback="plugin")


def _catalog_source(name: str, entry: RepositoryEntry, catalog: str) -> Source:
    """The Source a catalog entry installs as (a marketplace ``sha`` pin records its catalog)."""
    from . import registry as reg
    from .marketplace import is_safe_segment, plugin_profiles

    rs = entry.source
    profiles = rs.profiles
    if rs.plugin is not None and not is_safe_segment(rs.plugin):
        # The plugin name can't be a folder: nest its claude commands under the source name.
        safe = is_safe_segment(name)
        profiles = plugin_profiles(name if safe else None)
        where = f".claude/commands/{name}/" if safe else "flat in .claude/commands/"
        err.print(
            f"  [yellow]! {_e(name)}: plugin name '{_e(rs.plugin)}' isn't a safe folder name — "
            f"its commands install {_e(where)} instead. Use `--name` to choose the folder."
            "[/yellow]",
            soft_wrap=True,
        )
    if rs.type is not SourceType.GIT:
        return Source(
            name=name, type=SourceType.LOCAL, path=rs.path, subdir=rs.subdir, profiles=profiles
        )
    ref = rs.ref
    if rs.default_branch and rs.url:
        found = reg.default_branch(rs.url)
        if found is None:
            err.print(
                f"  [yellow]! {_e(name)}: couldn't read the default branch of {_e(rs.url)} — "
                f"used '{_e(ref)}'. Add the marketplace by a tree URL (…/tree/<branch>) to "
                "choose the branch.[/yellow]",
                soft_wrap=True,
            )
        else:
            ref = found
    return Source(
        name=name,
        type=SourceType.GIT,
        url=rs.url,
        ref=ref,
        subdir=rs.subdir,
        pinned_by=catalog if rs.pinned else None,
        profiles=profiles,
    )


def _same_source(a: Source, b: Source) -> bool:
    """Catalog-add identity (ADR-002 B): type, url or path, subdir and ref."""
    return (
        a.type,
        a.url or a.path,
        a.subdir or None,
        a.ref if a.type is SourceType.GIT else None,
    ) == (
        b.type,
        b.url or b.path,
        b.subdir or None,
        b.ref if b.type is SourceType.GIT else None,
    )


def _moves_marketplace_pin(existing: Source, new: Source) -> bool:
    """Re-adding a marketplace plugin whose ``sha`` moved: same repo, new pin (M1)."""
    return (
        new.pinned_by is not None
        and (existing.type, existing.url, existing.subdir or None)
        == (new.type, new.url, new.subdir or None)
        and existing.ref != new.ref
    )


def _installable(
    store: ConfigStore, src: Source, available: list[Component], name: str
) -> list[Component]:
    """The components that install on at least one active target (ADR-002 M2).

    A dry-run plan of the project with ``src`` and ``available`` added. None installable →
    print why and exit 1 before anything is written (the store is only saved on success).
    """
    from .reconcile import compute_desired

    config = store.parsed()
    ordered = list(dict.fromkeys(config.targets))  # .agentry.yml order, deterministic
    targets = ", ".join(ordered) or "none"
    if not available:
        err.print(
            f"[yellow]{_e(name)}: it ships no components agentry can install — nothing was "
            "added.[/yellow]"
        )
        raise typer.Exit(1)
    sources = [s for s in config.sources if s.name != src.name] + [src]
    known = {c.ref for c in config.components}
    comps = [*config.components, *(c for c in available if c.ref not in known)]
    trial = config.model_copy(update={"sources": sources, "components": comps})
    warnings: list[str] = []
    plan = compute_desired(_root(), trial, warnings)
    installs: set[str] = {loser for loser, *_ in plan.path_losers}
    for group in (plan.links, plan.copies, plan.transforms):
        installs.update(d.component for d in group)
    installs.update(d.component for d in plan.merges)
    installs.update(d.component for d in plan.link_merges)
    installs.update(d.component for d in plan.generates)
    keep = [c for c in available if c.ref in installs]
    if keep:
        return keep
    for w in warnings:
        if w.startswith((f"{name}/", f"source '{name}'")):
            err.print(f"  [yellow]! {_e(w)}[/yellow]", soft_wrap=True)
    ships = ", ".join(sorted({c.type.value for c in available}))
    verb = "doesn't" if len(ordered) == 1 else "don't"
    err.print(
        f"[yellow]{_e(name)}: none of its components install into your targets ({_e(targets)}) "
        f"— it ships {_e(ships)}, which {_e(targets)} {verb} support. Nothing was added.[/yellow]",
        soft_wrap=True,
    )
    raise typer.Exit(1)


def _select_components(
    repo: str, available: list[Component], names: list[str], types: list[ComponentType]
) -> list[Component]:
    """Narrow ``available`` by ``--type`` then by ``@name``; exit on a name that matches nothing."""
    pool = [c for c in available if c.type in types] if types else available
    if not names:
        return pool
    wanted = set(names)
    selected = [c for c in pool if c.name in wanted]
    missing = wanted - {c.name for c in selected}
    if missing:
        scope = f" of type {', '.join(t.value for t in types)}" if types else ""
        err.print(
            f"[red]Repository '{_e(repo)}' has no component{_e(scope)} named: {_e(', '.join(sorted(missing)))}.[/red]"
        )
        raise typer.Exit(1)
    return selected


def _interactive() -> bool:
    """Whether to prompt: stdin *and* stdout are terminals, and on Windows stdin is a real
    console. A Windows NUL device reports ``isatty()`` True, so scripts and CI that run
    ``agentry add … < NUL`` would otherwise get a prompt they can't answer. Never raises."""
    try:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            return False
        return sys.platform != "win32" or _windows_console(sys.stdin.fileno())
    except (AttributeError, OSError, ValueError):
        return False


def _windows_console(fd: int) -> bool:
    """True if ``fd`` is a Windows console handle (``GetConsoleMode`` succeeds).

    NUL, files and pipes fail it. Stdlib only; any failure counts as "not a console".
    """
    try:
        import ctypes
        import msvcrt
        from ctypes import wintypes

        handle = msvcrt.get_osfhandle(fd)  # type: ignore[attr-defined]
        mode = wintypes.DWORD()
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        return bool(kernel32.GetConsoleMode(wintypes.HANDLE(handle), ctypes.byref(mode)))
    except Exception:  # noqa: BLE001 — a probe: anything unexpected means "no console"
        return False


def _interactive_pick(available: list[Component], repo: str = "<repo>") -> list[Component]:
    """Prompt the user to pick from ``available``; default installs everything.

    No input (EOF) is the non-interactive outcome: everything, with a note on how to choose.
    """
    console.print(f"[bold]{_e(len(available))} component(s) available:[/bold]")
    for i, c in enumerate(available, 1):
        console.print(f"  [cyan]{i:>2}[/cyan]  [magenta]{_e(c.type.value)}[/magenta]/{_e(c.name)}")
    try:
        raw = Prompt.ask(
            "Install which? [dim](numbers comma-separated, 'a' for all, or a type name)[/dim]",
            default="a",
        )
    except EOFError:
        console.print(
            f"  [dim]no input — installing all {_e(len(available))} component(s). To choose, "
            f"use `{prog()} add {_e(repo)}@name[,name]` or `--type <type>`.[/dim]"
        )
        return available
    answer = raw.strip().lower()
    if answer in ("a", "all", ""):
        return available
    try:  # a type name installs that whole type
        ctype = ComponentType(answer)
        return [c for c in available if c.type is ctype]
    except ValueError:
        pass
    picks: list[Component] = []
    for tok in answer.split(","):
        tok = tok.strip()
        if tok.isdigit() and 1 <= int(tok) <= len(available):
            picks.append(available[int(tok) - 1])
    return picks


def _confirm_write(output: object) -> bool:
    """Ask before writing ``output``. With no terminal or no input, refuse: write nothing,
    point at ``--yes``, exit 1 (as ``target add`` does)."""
    refuse = (
        f"[red]Not writing {_e(output)} without confirmation.[/red] Re-run with `--yes` to apply."
    )
    if not _interactive():
        err.print(refuse)
        raise typer.Exit(1)
    try:
        return typer.confirm(f"Write {output}?")
    except (EOFError, typer.Abort):
        err.print(refuse)
        raise typer.Exit(1) from None


def _short_sha(sha: str) -> str:
    return sha[len("sha256:") : len("sha256:") + 12] if sha.startswith("sha256:") else sha[:12]


def _interactive_trust(source: str, sha: str) -> bool:
    """Prompt to trust a code-executing source. Declines silently when not a TTY (CI/scripts)."""
    if not _interactive():
        return False
    console.print(
        f"[yellow]Source '{_e(source)}' runs code at install (a generator)[/yellow], pinned at "
        f"[cyan]{_e(_short_sha(sha))}[/cyan]."
    )
    try:
        return typer.confirm(f"Trust '{source}' to execute its installer?", default=False)
    except (EOFError, typer.Abort):
        return False  # no input: decline, as when not a terminal


def _save_validated(store: ConfigStore, cfg: Config | None = None) -> None:
    """Persist a config edit only if the edited config still resolves every target.

    Every command that edits ``.agentry.yml`` and then syncs goes through here: the
    post-edit config is checked in memory first, so a typo'd target refuses the command
    with nothing written (an edit that *fixes* the typo passes). Exits 1 on refusal.
    ``cfg`` is the already-parsed edited config, when the caller has one.
    """
    try:
        check_targets(cfg if cfg is not None else store.parsed())
    except UnresolvedTargetError as exc:
        err.print(_e(exc), style="red")
        raise typer.Exit(1)
    store.save()


def _do_sync(
    *,
    update: bool = False,
    allow_run: bool = False,
    frozen: bool = False,
    allow_transform: bool = False,
    verbose: bool = False,
    update_only: frozenset[str] | None = None,
) -> None:
    try:
        res = sync(
            _root(),
            update=update,
            allow_run=allow_run,
            frozen=frozen,
            allow_transform=allow_transform,
            trust_callback=_interactive_trust,
            update_only=update_only,
        )
    except (ResolveError, DependencyError) as exc:
        err.print(f"[red]{_e(exc)}[/red]")
        raise typer.Exit(1)
    _print_result(res, verbose=verbose)


def _add_targets_and_sync(
    store: ConfigStore, names: list[str], *, verb: str = "Activated"
) -> tuple[list[str], list[str]]:
    """Add each of ``names`` to ``targets:`` (idempotent). Saves + syncs iff anything changed.

    Returns ``(added, already_active)``. Callers validate ``names`` themselves (e.g.
    resolvability) before calling this — this helper only handles the mutation + sync.
    """
    added = [n for n in names if store.add_target(n)]
    already = [n for n in names if n not in added]
    if added:
        _save_validated(store)
        console.print(f"[green]{_e(verb)}[/green] target(s): {_e(', '.join(added))}")
        _do_sync()
    return added, already


_ALLOW_RUN = typer.Option(
    False,
    "--allow-run",
    help="Permit components with a 'generate' spec to run their own installer commands.",
)

_FROZEN = typer.Option(
    False,
    "--frozen",
    help="Install strictly from .agentry.lock; fail if any source is unpinned or has drifted.",
)

_VERBOSE = typer.Option(
    False,
    "--verbose",
    "-v",
    help="Print every warning in full instead of summarizing repeated ones.",
)

_ALLOW_TRANSFORM = typer.Option(
    False,
    "--allow-transform",
    help="Permit components with an 'agent' transform to run the configured agent command.",
)


# -- top-level commands --------------------------------------------------


@app.command()
def version() -> None:
    """Print the agentry version."""
    console.print(f"agentry {_e(__version__)}")


@app.command()
def init(
    target: list[str] = typer.Option(
        None,
        "--target",
        "-t",
        help=f"Target AI tool(s): {', '.join(_BUILTIN_TARGET_ORDER)} (or a custom tool "
        "defined under target_profiles). Repeatable. Safe to re-run with new targets on an "
        "already-initialized project.",
    ),
    default_catalog: bool = typer.Option(
        True,
        "--default-catalog/--no-default-catalog",
        help="Register agentry's curated catalog so `agentry add <name>` works out of the "
        "box. Only applies the first time a project is initialized.",
    ),
) -> None:
    """Create .agentry.yml (or, on an existing project, add --target(s) to it and sync)."""
    root = _root()
    targets = _parse_targets(target)
    if ConfigStore.exists(root):
        if not targets:
            console.print(
                "[dim]Already initialized (.agentry.yml exists); no --target given, "
                f"nothing to do. Use `{prog()} target use <name>` to activate a target, "
                f"or `{prog()} sync` to reconcile.[/dim]"
            )
            raise typer.Exit(0)
        store = _load()
        added, already = _add_targets_and_sync(store, targets, verb="Added")
        if already:
            console.print(f"[dim]Already active: {_e(', '.join(already))}[/dim]")
        raise typer.Exit(0)

    targets = targets or [Target.CLAUDE]
    store = ConfigStore.create(root, targets, default_catalog=default_catalog)
    _save_validated(store)
    from .gitignore import ensure_gitignore

    changed = ensure_gitignore(root)
    console.print(f"[green]Initialized agentry[/green] for targets: {_e(', '.join(targets))}")
    if default_catalog:
        console.print(
            f"  [dim]catalog '{_e(DEFAULT_CATALOG_NAME)}' → {_e(DEFAULT_CATALOG_URL)}[/dim]"
        )
    if changed:
        console.print("  [dim]added .agentry/ to .gitignore[/dim]")


@app.command(name="list")
def list_components() -> None:
    """List components discovered across all sources, grouped by source, with their state."""
    store = _load()
    config = store.parsed()
    lock = load_lock(_root())

    declared = {c.ref: c for c in config.components}
    any_rows = False
    for src in config.sources:
        try:
            entry = lock.entry(src.name)
            resolve(_root(), src, pinned=entry.resolved if entry else None)
        except ResolveError as exc:
            err.print(f"  [yellow]! {_e(src.name)}: {_e(exc)}[/yellow]")
            continue

        # One table per source (plugin), sorted by type then name.
        found = sorted(
            discovery.discover(effective_root(_root(), src)),
            key=lambda d: (d.type.value, d.name),
        )
        if not found:
            continue
        any_rows = True
        table = Table(
            title=f"{_e(src.name)}  ([dim]{_e(len(found))} components[/dim])", show_lines=False
        )
        table.add_column("type", style="magenta")
        table.add_column("name", style="cyan")
        table.add_column("state")
        for d in found:
            comp = declared.get(f"{src.name}/{d.type.value}/{d.name}")
            if comp is None:
                state = "[dim]available[/dim]"
            elif comp.enabled:
                state = "[green]enabled[/green]"
            else:
                state = "[yellow]disabled[/yellow]"
            table.add_row(_e(d.type.value), _e(d.name), state)
        console.print(table)

    if not any_rows:
        console.print(f"[dim]No components found. Add a source with `{prog()} source add`.[/dim]")


@app.command(name="search")
def search_components(
    query: str = typer.Argument(None, help="Filter catalog repos by name/summary substring."),
) -> None:
    """Search catalogs for installable repos (and show locally-discovered components)."""
    from . import registry as reg

    store = _load()
    config = store.parsed()
    q = (query or "").lower()
    matched = False
    if config.repositories:
        try:
            repos = reg.list_repos(_root(), config)
        except reg.RegistryError as exc:
            err.print(f"[yellow]! {_e(exc)}[/yellow]")
            repos = []
        rows = [
            (rname, cname, entry)
            for cname, rname, entry in repos
            if not q or q in rname.lower() or q in (entry.summary or "").lower()
        ]
        if rows:
            matched = True
            table = Table(title="Catalog repositories")
            table.add_column("repo", style="cyan")
            table.add_column("catalog", style="dim")
            table.add_column("components")
            table.add_column("summary", style="dim")
            for rname, cname, entry in rows:
                scope = f"{len(entry.expose)} curated" if entry.expose else "whole repo"
                table.add_row(_e(rname), _e(cname), _e(scope), _e(entry.summary or ""))
            console.print(table)
            console.print(f"  [dim]install with `{prog()} add <repo>`[/dim]")
    if not query:
        # No filter: also fall back to the local component listing.
        list_components()
    elif not matched:
        console.print(f"[dim]No catalog repos match '{_e(query)}'.[/dim]")


@app.command()
def add(
    ref: str = typer.Argument(
        ..., help="Catalog repo (<repo> or <repo>@name[,name]) or full ref <source>/<type>/<name>"
    ),
    type_: list[str] = typer.Option(
        None,
        "--type",
        "-T",
        help="Catalog refs only: install only components of this type "
        "(skill/agent/command/hook/mcp). Repeatable.",
    ),
    path: str = typer.Option(
        None,
        "--path",
        help="Explicit artifact path within the source (e.g. '.' if the repo root is the skill). "
        "Bypasses convention/descriptor discovery.",
    ),
    generate_command: str = typer.Option(
        None,
        "--generate-command",
        help="Self-install via this command instead of linking an artifact "
        "(e.g. 'graphify install --project'). Requires --produces.",
    ),
    generate_setup: list[str] = typer.Option(
        None,
        "--generate-setup",
        help="Command(s) run before --generate-command (e.g. 'uv tool install graphifyy'). Repeatable.",
    ),
    produces: list[str] = typer.Option(
        None,
        "--produces",
        help="Path(s) the generate command creates; agentry tracks + cleans exactly these. "
        "Requires --generate-command. Repeatable.",
    ),
    source_name: str = typer.Option(
        None,
        "--name",
        help="Catalog refs only: name the new source this instead of the repo/plugin name.",
    ),
    allow_run: bool = _ALLOW_RUN,
    verbose: bool = _VERBOSE,
) -> None:
    """Enable a component and install it.

    REF is one of: a catalog repo name (``agentry add arckit`` — whole repo, or
    ``<catalog>/<repo>`` for one catalog's), a catalog repo with selected components
    (``agentry add arckit@code-review,lint``), or a full component ref
    ``<source>/<type>/<name>``. ``--type`` filters a catalog install by component type.
    """
    import shlex

    # A catalog ref is <repo>[@names] or <catalog>/<repo>[@names]; a manual
    # <source>/<type>/<name> ref has three parts and never contains '@'.
    head, _, names_raw = ref.partition("@")
    first, _, rest = head.partition("/")
    if "/" in head:
        cfg = _load().parsed()
        middle = rest.split("/", 1)[0]
        manual = (
            head.count("/") == 2
            and cfg.source(first) is not None
            and middle in {t.value for t in ComponentType}
        )
        catalogs = set() if manual else {r.name for r in cfg.repositories}
    else:
        catalogs = set()
    if "/" not in head or first in catalogs:
        catalog, repo = (first, rest) if first in catalogs else ("", head)
        names = [n.strip() for n in names_raw.split(",") if n.strip()] if names_raw else []
        _add_from_catalog(
            repo,
            names,
            types=_parse_types(type_),
            allow_run=allow_run,
            verbose=verbose,
            catalog=catalog or None,
            source_name=source_name,
        )
        return
    if source_name:
        err.print("[red]--name applies only to catalog refs.[/red]")
        raise typer.Exit(1)

    if type_:
        err.print(
            "[red]--type applies only to catalog refs, not a full <source>/<type>/<name> ref.[/red]"
        )
        raise typer.Exit(1)
    if not generate_command and (generate_setup or produces):
        # Like a new ref's, a declared ref's generator is given whole: these only qualify
        # --generate-command, so alone they would be silently dropped.
        given = "--generate-setup" if generate_setup else "--produces"
        err.print(
            f"[red]{given} needs --generate-command: a generator is given whole "
            f"(--generate-command, --produces, and any --generate-setup).[/red] "
            "Nothing was changed."
        )
        raise typer.Exit(1)
    source, ctype, name = _parse_ref(ref)
    store = _load()
    cfg = store.parsed()
    if cfg.source(source) is None:
        err.print(
            f"[red]Unknown source '{_e(source)}'. Add it first with `{prog()} source add`.[/red]"
        )
        raise typer.Exit(1)

    try:
        generate = None
        if generate_command is not None:
            generate = GeneratorSpec(
                setup=[shlex.split(s) for s in (generate_setup or [])],
                command=shlex.split(generate_command),
                produces=list(produces or []),
            )
        comp = Component(
            source=source, type=ctype, name=name, enabled=True, path=path, generate=generate
        )
    except ValueError as exc:
        err.print(f"[red]{_e(exc)}[/red]")
        raise typer.Exit(1)
    existing = cfg.find_component(comp.ref)
    if existing is not None:
        # Already declared (PM ruling c): update only the options that differ; never re-add,
        # never auto-enable. Nothing written ⇒ no sync.
        if _update_declared(store, existing, path=path, generate=generate):
            _do_sync(allow_run=allow_run, verbose=verbose)
        return
    store.add_component(comp)
    _save_validated(store)
    console.print(f"[green]Added[/green] {_e(ref)}")
    _do_sync(allow_run=allow_run, verbose=verbose)


def _update_declared(
    store: ConfigStore,
    existing: Component,
    *,
    path: str | None,
    generate: GeneratorSpec | None,
) -> bool:
    """``add <ref>`` on a ref already in ``.agentry.yml``. Returns True if it wrote anything.

    Only the options actually passed (and different) change, in the round-trip document;
    the edited config is then validated as a whole. If it's invalid, nothing is saved (the
    in-memory edit is dropped with the store) and it exits 1 naming the real conflict.
    """
    ref = existing.ref
    requested: dict[str, object] = {}
    if path is not None:
        requested["path"] = path
    if generate is not None:
        requested["generate"] = generate
    changed = store.update_component(ref, requested) if requested else {}
    if changed:
        try:
            cfg = store.parsed()
        except ValueError as exc:
            err.print(f"[red]{_e(_conflict_hint(existing, exc))}[/red] Nothing was changed.")
            raise typer.Exit(1) from None
        _save_validated(store, cfg)
        for fld, (old, new) in changed.items():
            for label, before, after in _changed_lines(fld, old, new):
                console.print(
                    f"[green]Updated[/green] {_e(ref)}: {_e(label)} {_e(before)} → {_e(after)}"
                )
    if not existing.enabled:
        console.print(
            f"{_e(ref)} is already declared but disabled — run `{prog()} enable {_e(ref)}`."
        )
    elif not changed:
        console.print(f"{_e(ref)} is already declared — no change.")
    return bool(changed)


def _conflict_hint(existing: Component, exc: ValueError) -> str:
    """What to do about an ``add`` option that clashes with the declared component."""
    from pydantic import ValidationError

    msgs = [e["msg"] for e in exc.errors()] if isinstance(exc, ValidationError) else [str(exc)]
    msg = " ".join(m.removeprefix("Value error, ") for m in msgs)
    ref = existing.ref
    if "set either 'path' or 'generate'" in msg:
        have, flag = (
            ("path", "--generate-command") if existing.path is not None else ("generate", "--path")
        )
        return (
            f"{ref} already has `{have}:` in .agentry.yml; a component can't have both `path` "
            f"and `generate`. Remove `{have}:` from it first, or drop {flag}."
        )
    if "'generate' and 'transform' are mutually exclusive" in msg:
        return (
            f"{ref} has `transform:` in .agentry.yml; a component can't have both `generate` "
            "and `transform`. Remove `transform:` from it first, or drop --generate-command."
        )
    return msg


def _changed_lines(fld: str, old: object, new: object) -> list[tuple[str, str, str]]:
    """``(label, before, after)`` for each ``Updated`` line of one changed field.

    A generator replaced by another lists only the parts that differ (``generate.produces``
    …), so a change to ``produces`` or ``setup`` alone never reads ``generate g → g``.
    """
    if isinstance(old, GeneratorSpec) and isinstance(new, GeneratorSpec):
        parts = (
            ("command", _argv(old.command), _argv(new.command)),
            ("setup", _setup(old.setup), _setup(new.setup)),
            ("produces", ", ".join(old.produces), ", ".join(new.produces)),
        )
        return [(f"{fld}.{name}", a, b) for name, a, b in parts if a != b]
    return [(fld, _shown_value(old), _shown_value(new))]


def _argv(argv: list[str]) -> str:
    import shlex

    return shlex.join(argv)


def _setup(setup: list[list[str]]) -> str:
    return "; ".join(_argv(cmd) for cmd in setup) or "none"


def _shown_value(value: object) -> str:
    """A config value for an ``Updated`` line: ``unset``, a path, or a generator's command."""
    if value is None:
        return "unset"
    if isinstance(value, GeneratorSpec):
        return _argv(value.command)
    return str(value)


@app.command()
def remove(ref: str = typer.Argument(..., help="Component ref: <source>/<type>/<name>")) -> None:
    """Remove a component from the config and uninstall it."""
    store = _load()
    if not store.remove_component(ref):
        err.print(f"[yellow]No such component: {_e(ref)}[/yellow]")
        raise typer.Exit(1)
    _save_validated(store)
    console.print(f"[red]Removed[/red] {_e(ref)}")
    _do_sync()


@app.command()
def enable(ref: str = typer.Argument(..., help="Component ref: <source>/<type>/<name>")) -> None:
    """Enable a component (installs it on sync)."""
    _set_enabled(ref, True)


@app.command()
def disable(ref: str = typer.Argument(..., help="Component ref: <source>/<type>/<name>")) -> None:
    """Disable a component (uninstalls it on sync, keeps the config entry)."""
    _set_enabled(ref, False)


def _set_enabled(ref: str, enabled: bool) -> None:
    store = _load()
    if not store.set_enabled(ref, enabled):
        err.print(f"[yellow]No such component: {_e(ref)}[/yellow]")
        raise typer.Exit(1)
    _save_validated(store)
    console.print(f"[green]{_e('Enabled' if enabled else 'Disabled')}[/green] {_e(ref)}")
    _do_sync()


@app.command(name="sync")
def sync_command(
    allow_run: bool = _ALLOW_RUN,
    frozen: bool = _FROZEN,
    allow_transform: bool = _ALLOW_TRANSFORM,
    verbose: bool = _VERBOSE,
) -> None:
    """Install everything per .agentry.yml + .agentry.lock (idempotent)."""
    _do_sync(allow_run=allow_run, frozen=frozen, allow_transform=allow_transform, verbose=verbose)


@app.command(name="install")
def install_command(
    allow_run: bool = _ALLOW_RUN,
    frozen: bool = _FROZEN,
    allow_transform: bool = _ALLOW_TRANSFORM,
    verbose: bool = _VERBOSE,
) -> None:
    """Alias for `sync`."""
    _do_sync(allow_run=allow_run, frozen=frozen, allow_transform=allow_transform, verbose=verbose)


@app.command()
def update(
    sources: list[str] = typer.Argument(
        None, help="Only update these sources (default: all). Others keep their lock pins."
    ),
    verbose: bool = _VERBOSE,
) -> None:
    """Re-resolve refs to latest, rewrite .agentry.lock, and reinstall.

    With SOURCES, only those sources move; every other source keeps its pinned revision.
    """
    if not sources:
        _report_marketplace_pins(_load().parsed(), None)
        _do_sync(update=True, verbose=verbose)
        return
    config = _load().parsed()
    known = {s.name for s in config.sources} | {e.name for e in load_lock(_root()).sources}
    unknown = [n for n in sources if n not in known]
    if unknown:
        parts = []
        for n in unknown:
            guess = closest(n, known)
            parts.append(
                f"unknown source '{n}'" + (f" — did you mean '{guess}'?" if guess else ".")
            )
        err.print(
            _e(" ".join(parts) + f" Nothing was changed. See `{prog()} source list`."),
            style="red",
        )
        raise typer.Exit(1)
    _report_marketplace_pins(config, set(sources))
    _do_sync(update=True, verbose=verbose, update_only=frozenset(sources))


def _report_marketplace_pins(config: Config, names: set[str] | None) -> None:
    """M1: a marketplace ``sha`` pin is never a silent no-op on ``update``."""
    for src in config.sources:
        if names is not None and src.name not in names:
            continue
        if src.pinned_by and _is_sha(src.ref):
            console.print(
                f"  {_e(src.name)}: pinned to {_e(src.ref[:7])} by marketplace "
                f"'{_e(src.pinned_by)}' — not moved. Re-run `{prog()} add {_e(src.name)}` to take "
                "the marketplace's current pin.",
                soft_wrap=True,
            )


def _is_sha(ref: str) -> bool:
    return len(ref) == 40 and all(c in "0123456789abcdef" for c in ref.lower())


@app.command(name="deps")
def deps_cmd() -> None:
    """Show the resolved dependency map (the transitive closure of enabled components)."""
    store = _load()
    config = store.parsed()
    try:
        graph, _ = deps.resolve_graph(_root(), config, load_lock(_root()))
    except (ResolveError, DependencyError) as exc:
        err.print(f"[red]{_e(exc)}[/red]")
        raise typer.Exit(1)

    roots = [c.ref for c in config.components if c.enabled]
    if not roots:
        console.print("[dim]No enabled components — nothing to resolve.[/dim]")
        return

    children: dict[str, list[str]] = {}
    for edge in graph.edges:
        children.setdefault(edge.dependent, []).append(edge.dependency)

    tree = Tree("dependencies")
    path: set[str] = set()

    def add(ref: str, branch: Tree) -> None:
        label = f"[cyan]{_e(ref)}[/cyan]" + (
            " [blue](dep)[/blue]" if ref in graph.transitive else ""
        )
        node = branch.add(label)
        for child in children.get(ref, []):
            if child in path:
                node.add(f"[cyan]{_e(child)}[/cyan] [yellow](cycle)[/yellow]")
                continue
            path.add(child)
            add(child, node)
            path.discard(child)

    for r in roots:
        path.add(r)
        add(r, tree)
        path.discard(r)
    console.print(tree)
    for w in graph.warnings:
        err.print(f"[yellow]! {_e(w)}[/yellow]")


@app.command(name="status")
def status_cmd() -> None:
    """Show drift between the config and what's installed on disk."""
    try:
        rows, warnings = status(_root())
    except (ResolveError, DependencyError) as exc:
        err.print(f"[red]{_e(exc)}[/red]")
        raise typer.Exit(1)
    table = Table(title="Install status")
    table.add_column("ref", style="cyan")
    table.add_column("target")
    table.add_column("where", style="dim")
    table.add_column("state")
    style = {"ok": "green", "ok (kept)": "green", "missing": "red", "drift": "yellow"}
    for r in rows:
        table.add_row(
            _e(r.ref), _e(r.target), _e(r.where), f"[{style.get(r.state, 'white')}]{_e(r.state)}[/]"
        )
    if rows:
        console.print(table)
        for r in rows:
            if r.note:
                console.print(f"[yellow]  {escape(f'{r.ref} → {r.target}: {r.note}')}[/yellow]")
    else:
        console.print("[dim]Nothing installed yet.[/dim]")
    for w in warnings:
        err.print(f"[yellow]! {_e(w)}[/yellow]")


@app.command(name="doctor")
def doctor_cmd(
    strict: bool = typer.Option(
        False, "--strict", help="Treat warnings as failures too (exit 1 on any issue; for CI)."
    ),
) -> None:
    """Preflight the project: surface undefined targets, unprovided components, unset ${VARs},
    unsupported type/target combos, and drift — loudly, before they bite.

    Exits 1 if any **error** is found (or any warning under `--strict`); 0 when clean.
    """
    from .doctor import run_checks

    try:
        checks = run_checks(_root())
    except FileNotFoundError as exc:
        err.print(f"[red]{_e(exc)}[/red]")
        raise typer.Exit(1)
    except (ResolveError, DependencyError) as exc:
        err.print(f"[red]{_e(exc)}[/red]")
        raise typer.Exit(1)

    mark = {"error": "[red]✗[/red]", "warn": "[yellow]![/yellow]", "ok": "[green]✓[/green]"}
    for c in checks:
        out = err if c.level == "error" else console
        out.print(f"  {mark.get(c.level, '?')} [dim]{c.category}[/dim]  {escape(c.message)}")
    errors = sum(c.level == "error" for c in checks)
    warns = sum(c.level == "warn" for c in checks)
    if errors:
        err.print(f"[red]doctor: {_e(errors)} error(s), {_e(warns)} warning(s).[/red]")
        raise typer.Exit(1)
    if warns:
        msg = f"doctor: 0 errors, {warns} warning(s)."
        if strict:
            err.print(f"[red]{_e(msg)} (--strict)[/red]")
            raise typer.Exit(1)
        console.print(f"[yellow]{_e(msg)}[/yellow]")
        return
    console.print("[green]doctor: all checks passed.[/green]")


def _source_provenance(store: ConfigStore, source_name: str) -> str:
    """One-line provenance for a source: where it came from and the pinned revision."""
    lock = load_lock(_root())
    entry = lock.entry(source_name)
    src = next((s for s in store.parsed().sources if s.name == source_name), None)
    if entry is None:
        return f"{_e(source_name)} [dim](unresolved — run `{prog()} sync`)[/dim]"
    resolved = entry.resolved
    short = (
        resolved[len("sha256:") : len("sha256:") + 12]
        if resolved.startswith("sha256:")
        else resolved[:12]
    )
    if entry.type is SourceType.GIT:
        where = entry.url or (src.url if src else "?")
        return f"{_e(source_name)} [dim]git[/dim] {_e(where)} @ [cyan]{_e(short)}[/cyan] (ref {_e(entry.ref or (src.ref if src else '?'))})"
    where = entry.path or (src.path if src else "?")
    return f"{_e(source_name)} [dim]local[/dim] {_e(where)} @ [cyan]{_e(short)}[/cyan]"


def _fragment_file(ref: str) -> str:
    """``s/hook/hooks-cursor`` -> ``hooks-cursor.json`` (merge fragments are JSON files)."""
    _, ctype, name = ref.split("/", 2)
    return f"{name}{TYPE_EXT.get(ComponentType(ctype), '')}"


def _plugin_origin(store: ConfigStore, component: Component) -> str | None:
    """``.claude-plugin/plugin.json (hooks)`` when a component is inline in a plugin.json."""
    src = store.parsed().source(component.source)
    if src is None or component.type not in MERGE_TYPES:
        return None
    sp = effective_root(_root(), src)
    if not sp.exists():
        return None
    if component.path is not None:
        artifact: Path | None = sp / component.path
    else:
        artifact = discovery.index(sp).get((component.type, component.name))
    return None if artifact is None else plugin_manifest.origin(artifact, component.type)


@app.command(name="why")
def why_cmd(ref: str = typer.Argument(..., help="Component ref: <source>/<type>/<name>.")) -> None:
    """Explain a component: where it came from (source + pinned revision) and where it installs.

    Provenance with no guessing — the counter to silent target autodetection.
    """
    store = _load()
    component = store.parsed().find_component(ref)
    if component is None:
        err.print(f"[red]No such component in config: {_e(ref)}[/red]")
        raise typer.Exit(1)
    try:
        rows, warnings = status(_root())
    except (ResolveError, DependencyError) as exc:
        err.print(f"[red]{_e(exc)}[/red]")
        raise typer.Exit(1)

    tree = Tree(
        f"[cyan]{_e(ref)}[/cyan]" + ("" if component.enabled else " [yellow](disabled)[/yellow]")
    )
    tree.add(f"source: {_source_provenance(store, component.source)}")
    defined_in = _plugin_origin(store, component)
    if defined_in is not None:
        tree.add(f"defined in: {_e(defined_in)}")
    own = store.parsed().source(component.source)
    for tname, rules in (own.profiles if own is not None else {}).items():
        if component.type in rules:  # the source's own profile decided where this installs
            tree.add(f"placement: source profile ({_e(tname)}.{_e(component.type.value)})")
    targets = tree.add("installs to")
    style = {"ok": "green", "ok (kept)": "green", "missing": "red", "drift": "yellow"}
    mine = [r for r in rows if r.ref == ref]
    # Targets where a same-source per-harness variant installs instead of this component.
    replaced_by = [r for r in rows if r.replaces == ref]
    if mine or replaced_by:
        for r in mine:
            via = ""
            if r.replaces is not None:
                via = (
                    f" ← {_e(_fragment_file(r.ref))} (variant; replaces "
                    f"{_e(_fragment_file(r.replaces))})"
                )
            targets.add(
                f"[bold]{_e(r.target)}[/bold]{via}  [dim]{_e(r.where)}[/dim]  "
                f"[{style.get(r.state, 'white')}]{_e(r.state)}[/]"
            )
        for r in replaced_by:
            targets.add(f"[bold]{_e(r.target)}[/bold]  [dim]replaced by {_e(r.ref)}[/dim]")
    else:
        targets.add("[dim]no target resolves this component[/dim]")
    if component.keep:
        kept = tree.add("keeps (yours, never written or removed by agentry)")
        for entry in component.keep:
            kept.add(entry)
    console.print(tree)
    for w in warnings:
        err.print(f"[yellow]! {_e(w)}[/yellow]")


@app.command(
    name="keep",
    help=(
        "Keep your own value for a merged entry: agentry stops writing or removing it.\n\n"
        "Adds KEY to the component's keep: list in .agentry.yml, then syncs. "
        "To hand the entry back, remove it from keep: and delete your entry; "
        "the next sync re-creates agentry's."
    ),
)
def keep_cmd(
    ref: str = typer.Argument(..., help="Component ref: <source>/<type>/<name>."),
    key: str = typer.Argument(
        ..., help="Merged entry to keep as yours: '<key>' (all targets) or '<target>:<key>'."
    ),
) -> None:
    try:
        scope, _ = parse_keep(key, ref)
    except ValueError as exc:
        err.print(escape(str(exc)), style="red")
        raise typer.Exit(1)
    store = _load()
    config = store.parsed()
    component = config.find_component(ref)
    if component is None:
        err.print(escape(f"No such component in config: {ref}"), style="red")
        raise typer.Exit(1)
    if scope is not None:
        installs_into = component.applies_to(config.targets)
        if scope in component.inactive_targets(config.targets) and scope in resolve_targets(config):
            err.print(
                escape(
                    f"target '{scope}' isn't in the project's targets — add it with "
                    f"`{prog()} target use {scope}`, or keep the bare '<key>' for the targets "
                    f"{ref} does install into."
                ),
                style="red",
            )
            raise typer.Exit(1)
        if scope not in installs_into:
            err.print(
                escape(
                    f"Unknown target '{scope}' for {ref} — it installs into: "
                    f"{', '.join(installs_into) or '(no targets)'}. Use '<target>:<key>' with "
                    "one of those, or a bare '<key>' for all of them."
                ),
                style="red",
            )
            raise typer.Exit(1)
    if not store.add_keep(ref, key):
        console.print(escape(f"{ref} already keeps {key}"), style="dim")
        return
    _save_validated(store)
    console.print(f"[green]Keeping[/green] {escape(key)} for {escape(ref)}")
    _do_sync()


@app.command(name="trust")
def trust_cmd(
    source: str = typer.Argument(..., help="Source name to trust for install-time code execution."),
) -> None:
    """Record consent for a source to run code at install (generators).

    The decision is pinned to the source's resolved SHA in ``.agentry.lock`` — if the source
    later moves to a new revision, trust is dropped and must be re-confirmed.
    """
    root = _root()
    lock = load_lock(root)
    entry = lock.entry(source)
    if entry is None:
        err.print(
            f"[red]No resolved source '{_e(source)}' in {_e(LOCK_NAME)} — run `{prog()} sync` first.[/red]"
        )
        raise typer.Exit(1)
    if entry.trusted:
        console.print(
            f"[green]Source '{_e(source)}' is already trusted[/green] @ "
            f"[cyan]{_e(_short_sha(entry.resolved))}[/cyan]"
        )
        return
    entry.trusted = True
    save_lock(root, lock)
    console.print(
        f"[green]Trusted source[/green] {_e(source)} @ [cyan]{_e(_short_sha(entry.resolved))}[/cyan]"
    )


# -- source sub-commands -------------------------------------------------


@source_app.command("add")
def source_add(
    name: str = typer.Argument(..., help="Logical name for the source."),
    location: str = typer.Argument(..., help="Git URL, or local path with --local."),
    ref: str = typer.Option("main", "--ref", "-r", help="Git branch/tag/commit."),
    local: bool = typer.Option(False, "--local", help="Treat location as a local directory."),
    subdir: str = typer.Option(
        None,
        "--subdir",
        help="Subdirectory within the source where components live (monorepo support).",
    ),
    full_clone: bool = typer.Option(
        False,
        "--full-clone",
        help="Keep the whole git repo (all branches, tags, history) instead of only the "
        "pinned commit.",
    ),
) -> None:
    """Register a source, download it, and sync."""
    store = _load()
    if local and full_clone:
        err.print("[red]--full-clone applies to git sources, not --local ones.[/red]")
        raise typer.Exit(1)
    src = (
        Source(name=name, type=SourceType.LOCAL, path=location, subdir=subdir)
        if local
        else Source(
            name=name,
            type=SourceType.GIT,
            url=location,
            ref=ref,
            subdir=subdir,
            full_clone=full_clone,
        )
    )
    try:
        store.add_source(src)
    except ValueError as exc:
        err.print(f"[red]{_e(exc)}[/red]")
        raise typer.Exit(1)
    _save_validated(store)
    console.print(f"[green]Added source[/green] {_e(name)}")
    _do_sync()
    # Provenance at first install: show exactly what was pinned (URL/path + resolved SHA),
    # so a new source's origin is visible up front rather than only via a later `agentry why`.
    console.print(f"  [dim]provenance:[/dim] {_source_provenance(_load(), name)}")


@source_app.command("remove")
def source_remove(name: str = typer.Argument(..., help="Source name to remove.")) -> None:
    """Remove a source and uninstall its components."""
    store = _load()
    if not store.remove_source(name):
        err.print(f"[yellow]No such source: {_e(name)}[/yellow]")
        raise typer.Exit(1)
    _save_validated(store)
    console.print(f"[red]Removed source[/red] {_e(name)}")
    _do_sync()


@source_app.command("list")
def source_list() -> None:
    """List configured sources with their locked revision."""
    store = _load()
    config = store.parsed()
    lock = load_lock(_root())
    table = Table(title="Sources")
    table.add_column("name", style="cyan")
    table.add_column("type")
    table.add_column("location", style="dim")
    table.add_column("ref")
    table.add_column("locked")
    for s in config.sources:
        entry = lock.entry(s.name)
        locked = _e(entry.resolved[:12]) if entry else "[dim]—[/dim]"
        table.add_row(
            _e(s.name),
            _e(s.type.value),
            _e(s.url or s.path or ""),
            _e(s.ref) if s.type is SourceType.GIT else "—",
            locked,
        )
    if config.sources:
        console.print(table)
    else:
        console.print("[dim]No sources configured.[/dim]")


# -- catalog sub-commands ------------------------------------------------


@catalog_app.command("add")
def catalog_add(
    name: str = typer.Argument(..., help="Logical name for the catalog."),
    location: str = typer.Argument(
        ..., help="Catalog file path or http(s) URL (a github.com blob URL works directly)."
    ),
) -> None:
    """Register a catalog so `agentry add <repo-name>` can resolve a whole repo."""
    from .models import Registry

    store = _load()
    try:
        store.add_repository(Registry(name=name, location=location))
    except ValueError as exc:
        err.print(f"[red]{_e(exc)}[/red]")
        raise typer.Exit(1)
    store.save()  # no sync: catalogs are how a missing target gets fixed
    console.print(f"[green]Added catalog[/green] {_e(name)} → [dim]{_e(location)}[/dim]")
    # A marketplace reports what it skipped (unsupported sources, bad entries, ignored fields).
    from . import registry as reg

    registry = Registry(name=name, location=location)
    try:
        index = reg.load_catalog(_root(), registry)
        notes = reg.catalog_warnings(_root(), registry)
    except reg.RegistryError as exc:
        err.print(f"  [yellow]! {_e(exc)}[/yellow]", soft_wrap=True)
        return
    for w in notes:
        err.print(f"  [yellow]! {_e(w)}[/yellow]", soft_wrap=True)
    if notes or index.repositories:
        console.print(
            f"  [dim]{_e(len(index.repositories))} repo(s) listed — see `{prog()} search`[/dim]"
        )


@catalog_app.command("remove")
def catalog_remove(name: str = typer.Argument(..., help="Catalog name to remove.")) -> None:
    """Remove a catalog (does not uninstall repos already added from it)."""
    store = _load()
    if not store.remove_repository(name):
        err.print(f"[yellow]No such catalog: {_e(name)}[/yellow]")
        raise typer.Exit(1)
    store.save()  # no sync: catalogs are how a missing target gets fixed
    console.print(f"[red]Removed catalog[/red] {_e(name)}")


@catalog_app.command("list")
def catalog_list() -> None:
    """List configured catalogs and the repos they offer."""
    from . import registry as reg

    store = _load()
    config = store.parsed()
    if not config.repositories:
        console.print(f"[dim]No catalogs configured. Add one with `{prog()} catalog add`.[/dim]")
        return
    table = Table(title="Catalogs")
    table.add_column("catalog", style="cyan")
    table.add_column("location", style="dim")
    for r in config.repositories:
        table.add_row(_e(r.name), _e(r.location))
    console.print(table)
    try:
        repos = reg.list_repos(_root(), config)
    except reg.RegistryError as exc:
        err.print(f"[yellow]! {_e(exc)}[/yellow]")
        return
    if repos:
        rt = Table(title="Available repositories")
        rt.add_column("repo", style="cyan")
        rt.add_column("catalog", style="dim")
        rt.add_column("components")
        rt.add_column("summary", style="dim")
        for cname, rname, entry in repos:
            scope = f"{len(entry.expose)} curated" if entry.expose else "whole repo"
            rt.add_row(_e(rname), _e(cname), _e(scope), _e(entry.summary or ""))
        console.print(rt)


DEFAULT_CATALOG = Path("registry/repositories.json")


@catalog_app.command("add-repo")
def catalog_add_repo(
    git_url: str = typer.Argument(
        ...,
        help="Git repo URL (a github.com/owner/repo or .../tree/<ref>/<subdir> URL works).",
    ),
    name: str = typer.Argument(
        None, help="Repo name in the catalog (default: derived from the URL)."
    ),
    ref: str = typer.Option(
        None, "--ref", help="Git ref (default: main, or inferred from a /tree/<ref> URL)."
    ),
    subdir: str = typer.Option(
        None, "--subdir", help="Component subdir within the repo (or inferred from the URL)."
    ),
    summary: str = typer.Option(None, "--summary", help="One-line summary for the entry."),
    discover: bool = typer.Option(
        False, "--discover", help="Clone the repo and pre-fill `expose` from discovered components."
    ),
    file: Path = typer.Option(DEFAULT_CATALOG, "--file", help="Catalog file to edit."),
    force: bool = typer.Option(
        False, "--force", help="Overwrite an existing entry of the same name."
    ),
) -> None:
    """Add a git/GitHub repo as an entry in a catalog file (registry/repositories.json).

    Authors a catalog (the inverse of `catalog add`, which registers a catalog to consume).
    """
    from . import discovery
    from . import registry as reg
    from .models import ExposeEntry, RegistrySource, RepositoryEntry, Source
    from .resolver import ResolveError, effective_root, resolve

    clean_url, url_ref, url_subdir, default_name = reg.parse_repo_url(git_url)
    entry_name = name or default_name
    entry_ref = ref or url_ref or "main"
    entry_subdir = subdir or url_subdir

    expose: list[ExposeEntry] | None = None
    if discover:
        source = Source(
            name=entry_name,
            type=SourceType.GIT,
            url=clean_url,
            ref=entry_ref,
            subdir=entry_subdir,
        )
        try:
            resolve(_root(), source, pinned=None)
            found = discovery.discover(effective_root(_root(), source))
        except (ResolveError, OSError) as exc:
            err.print(f"[red]discover failed: {_e(exc)}[/red]")
            raise typer.Exit(1)
        expose = [ExposeEntry(type=d.type, name=d.name) for d in found]
        console.print(f"  [dim]discovered {_e(len(expose))} component(s)[/dim]")

    try:
        entry = RepositoryEntry(
            summary=summary,
            source=RegistrySource(
                type=SourceType.GIT, url=clean_url, ref=entry_ref, subdir=entry_subdir
            ),
            expose=expose,
        )
        reg.add_entry(file, entry_name, entry, force=force)
    except (reg.RegistryError, ValueError) as exc:
        err.print(f"[red]{_e(exc)}[/red]")
        raise typer.Exit(1)

    scope = f"{len(expose)} curated" if expose else "whole repo"
    console.print(
        f"[green]Added[/green] {_e(entry_name)} → [dim]{_e(file)}[/dim] ([cyan]{_e(scope)}[/cyan])"
    )


# -- target sub-commands -------------------------------------------------


def _describe_overlay(profile: dict[ComponentType, ProfileRule]) -> list[str]:
    """One human-readable line per component type in a driver overlay, for the prompt."""
    lines: list[str] = []
    for ctype, rule in sorted(profile.items(), key=lambda kv: kv[0].value):
        where = " -> ".join(x for x in (rule.dest, rule.file) if x)
        lines.append(f"  {ctype.value:9} {rule.strategy.value:11} {where}")
    return lines


@target_app.command("add")
def target_add(
    name: str = typer.Argument(..., help="Driver-overlay name published by a catalog."),
    catalog: str = typer.Option(None, "--catalog", "-c", help="Restrict to this catalog."),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Skip the confirmation prompt (auto-apply; for CI)."
    ),
) -> None:
    """Install a shared driver overlay into `.agentry.yml` `target_profiles`, then sync.

    A catalog can publish *driver overlays* — named definitions of how some agent installs
    each component type. Installing one makes that target resolvable without hand-writing
    `target_profiles`: the community-driver layer. Universality you don't have to author.
    """
    from . import registry as reg

    store = _load()
    config = store.parsed()
    if not config.repositories:
        err.print(
            f"[red]No catalogs configured.[/red] "
            f"Add one with `{prog()} catalog add <name> <file-or-url>`."
        )
        raise typer.Exit(1)
    try:
        match = reg.find_target(_root(), config, name, catalog=catalog)
    except reg.RegistryError as exc:
        err.print(f"[red]{_e(exc)}[/red]")
        raise typer.Exit(1)
    if match is None:
        where = f" in catalog '{catalog}'" if catalog else ""
        err.print(
            f"[red]No driver overlay named '{_e(name)}'{_e(where)}.[/red] "
            f"Run `{prog()} target list` to see what's available."
        )
        raise typer.Exit(1)
    registry, profile = match
    # A driver overlay dictates *where in the project* every component type gets written,
    # and it arrives over the network from a third-party catalog. Show the destinations and
    # get consent before merging it in and syncing — the same posture as the generator gate.
    console.print(
        f"Driver overlay [cyan]{_e(name)}[/cyan] [dim](from catalog '{_e(registry.name)}')[/dim] "
        "will install components to:"
    )
    for line in _describe_overlay(profile):
        console.print(f"[dim]{_e(line)}[/dim]")
    if not yes:
        refuse = (
            f"[red]Refusing to add overlay '{_e(name)}' without confirmation.[/red] "
            "Re-run with `--yes` to accept these destinations non-interactively."
        )
        if not _interactive():
            err.print(refuse)
            raise typer.Exit(1)
        try:
            accepted = typer.confirm(f"Add driver overlay '{name}' and sync?", default=False)
        except (EOFError, typer.Abort):
            err.print(refuse)  # no input: the non-interactive refusal
            raise typer.Exit(1) from None
        if not accepted:
            console.print("[dim]Aborted — nothing was written.[/dim]")
            raise typer.Exit(1)
    if store.merge_target_profiles({name: profile}):
        _save_validated(store)
        console.print(
            f"[green]Added[/green] driver overlay [cyan]{_e(name)}[/cyan] [dim](from {_e(registry.name)})[/dim]"
        )
    else:
        console.print(
            f"[dim]Target '{_e(name)}' already has profile rules in .agentry.yml — left as-is.[/dim]"
        )
    _do_sync()


@target_app.command("use")
def target_use(
    name: str = typer.Argument(
        ...,
        help="Target to activate: a built-in (see `target drivers`) or a name already "
        "defined under target_profiles (e.g. via `target add`).",
    ),
) -> None:
    """Activate a target for this project: add it to `targets:` in .agentry.yml, then sync.

    Only resolvable names are accepted — a built-in driver, or a target already defined
    under `target_profiles`. For a community driver overlay that isn't installed yet, run
    `target add <name>` first, then `target use <name>`.
    """
    store = _load()
    config = store.parsed()
    if not is_builtin(name) and name not in config.target_profiles:
        guess = suggest_target(name, config)
        hint = f" — did you mean '{_e(guess)}'?" if guess else "."
        err.print(
            f"[red]'{_e(name)}' isn't a built-in target and has no target_profiles entry"
            f"{hint}[/red] "
            f"Built-ins: {_e(', '.join(_BUILTIN_TARGET_ORDER))}. "
            f"For a community driver overlay, run `{prog()} target add {_e(name)}` first, "
            f"then `{prog()} target use {_e(name)}`."
        )
        raise typer.Exit(1)
    if name in config.targets:
        console.print(f"[dim]Target '{_e(name)}' is already active.[/dim]")
        raise typer.Exit(0)
    _add_targets_and_sync(store, [name])


@target_app.command("drivers")
def target_drivers() -> None:
    """List agentry's built-in target drivers (agents supported out of the box)."""
    for name in _BUILTIN_TARGET_ORDER:
        console.print(name)


@target_app.command("list")
def target_list() -> None:
    """Show targets in use, whether each resolves, and installable overlays from catalogs."""
    from . import registry as reg

    store = _load()
    config = store.parsed()
    active = config.active_targets()
    available: dict[str, str] = {}
    try:
        for cat, tname, _ in reg.list_targets(_root(), config):
            available.setdefault(tname, cat)
    except reg.RegistryError as exc:
        err.print(f"[yellow]! {_e(exc)}[/yellow]")

    table = Table(title="Targets in use")
    table.add_column("target", style="cyan")
    table.add_column("status")
    table.add_column("source", style="dim")
    for t in sorted(active):
        if is_builtin(t):
            table.add_row(_e(t), "[green]resolved[/green]", "built-in")
        elif t in config.target_profiles:
            table.add_row(_e(t), "[green]resolved[/green]", ".agentry.yml profile")
        elif t in available:
            table.add_row(
                _e(t),
                "[yellow]overlay available[/yellow]",
                f"`{prog()} target add {_e(t)}` (from {_e(available[t])})",
            )
        else:
            table.add_row(_e(t), "[red]unresolved[/red]", "no built-in, profile, or overlay")
    if active:
        console.print(table)
    else:
        console.print("[dim]No targets configured.[/dim]")
    # Named in some component's `targets:` but not switched on project-wide: those
    # components skip it (component targets only narrow the project's list).
    referenced = sorted(config.referenced_targets() - active)
    if referenced:
        console.print("\n[bold]Referenced but not active[/bold] [dim](components skip these)[/dim]")
        for t in referenced:
            users = ", ".join(c.ref for c in config.components if c.targets and t in c.targets)
            console.print(
                f"  [cyan]{_e(t)}[/cyan] [dim]← {_e(users)}[/dim] — activate with "
                f"`{prog()} target use {_e(t)}`"
            )
    extras = sorted((t, c) for t, c in available.items() if t not in active)
    if extras:
        console.print(
            "\n[dim]Other installable overlays:[/dim] "
            + ", ".join(f"[cyan]{_e(t)}[/cyan] [dim]({_e(c)})[/dim]" for t, c in extras)
        )


# -- import sub-commands -------------------------------------------------


@import_app.command("apm")
def import_apm(
    file: Path = typer.Option(Path("apm.yml"), "--file", "-f", help="Path to the apm.yml."),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Show what would be imported; write nothing."
    ),
) -> None:
    """Translate a Microsoft apm project (`apm.yml`) into `.agentry.yml`.

    Maps apm dependencies to agentry sources + components, inline MCP servers to MCP fragments,
    and apm targets to agentry targets. Run `agentry sync` afterwards to install. Anything that
    can't be inferred offline is reported as a warning pointing at `agentry add` / `agentry list`.
    """
    import json as _json

    from ruamel.yaml import YAML

    from .apm_import import translate_apm

    path = file if file.is_absolute() else _root() / file
    if not path.is_file():
        err.print(f"[red]No apm manifest at {_e(path)}.[/red] Point at one with `--file`.")
        raise typer.Exit(1)
    try:
        doc = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 — surface any parse error as a clean CLI message
        err.print(f"[red]Could not parse {_e(path)}: {_e(exc)}[/red]")
        raise typer.Exit(1)

    result = translate_apm(doc)
    mcp_source = "apm-import"

    # Summary of the planned import.
    console.print(f"[bold]Importing[/bold] {_e(path)}")
    for s in result.sources:
        where = s.url or s.path
        console.print(
            f"  [green]source[/green] {_e(s.name)} [dim]({_e(s.type.value)} {_e(where)})[/dim]"
        )
    for c in result.components:
        console.print(f"  [green]component[/green] {_e(c.ref)}")
    for name in result.mcp_fragments:
        console.print(
            f"  [green]mcp[/green] {_e(name)} [dim](→ {_e(mcp_source)}/mcp/{_e(name)}.json)[/dim]"
        )
    for w in result.warnings:
        err.print(f"  [yellow]! {_e(w)}[/yellow]")

    if dry_run:
        console.print("[dim]--dry-run: nothing written.[/dim]")
        return
    if not (result.sources or result.components or result.mcp_fragments):
        console.print("[dim]Nothing to import.[/dim]")
        return

    # Materialize inline MCP servers as a committed local source of fragments.
    if result.mcp_fragments:
        mcp_dir = _root() / mcp_source / "mcp"
        mcp_dir.mkdir(parents=True, exist_ok=True)
        for name, frag in result.mcp_fragments.items():
            (mcp_dir / f"{name}.json").write_text(
                _json.dumps(frag, indent=2) + "\n", encoding="utf-8"
            )
        result.sources.append(Source(name=mcp_source, type=SourceType.LOCAL, path=mcp_source))
        for name in result.mcp_fragments:
            result.components.append(
                Component(source=mcp_source, type=ComponentType.MCP, name=name)
            )

    if ConfigStore.exists(_root()):
        store = ConfigStore.load(_root())
        if result.targets and set(result.targets) - set(store.parsed().targets):
            err.print(
                "  [yellow]! apm targets "
                f"{_e(result.targets)} not added — edit `targets` in .agentry.yml if you want them[/yellow]"
            )
    else:
        store = ConfigStore.create(_root(), result.targets or [Target.CLAUDE], default_catalog=True)
    for s in result.sources:
        store.add_source(s)
    for c in result.components:
        store.add_component(c)
    _save_validated(store)

    console.print(
        f"[green]Imported[/green] {_e(len(result.sources))} source(s), "
        f"{_e(len(result.components))} component(s) into .agentry.yml. "
        f"Review it, then run [bold]{prog()} sync[/bold]."
    )


# -- emit sub-commands ---------------------------------------------------


@emit_app.command("agents-md")
def emit_agents_md(
    output: Path = typer.Option(Path("AGENTS.md"), "--output", "-o", help="File to write."),
    check: bool = typer.Option(
        False, "--check", help="Verify the file is up to date; exit 1 if not (for CI). No write."
    ),
    agent: bool = typer.Option(
        False, "--agent", help="Synthesize via your configured agent CLI instead of concatenating."
    ),
    allow_transform: bool = typer.Option(
        False, "--allow-transform", help="Permit --agent to run the configured agent command."
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Skip the confirmation prompt (auto-apply; for CI)."
    ),
) -> None:
    """Compose a portable AGENTS.md from this project's skills/agents/commands.

    Default (deterministic) mode concatenates component bodies — same inputs produce the same
    bytes, so the result is safe to commit and verify in CI with `--check`. With `--agent`, the
    content is instead *synthesized* by your own agent CLI (configured under `transform.command`
    in .agentry.yml); that runs only with `--allow-transform`, previews a diff, and asks before
    writing (skip the prompt with `--yes`).
    """
    from .emit import (
        TransformError,
        build_synthesis_prompt,
        compose_agents_md,
        gather_items,
        run_agent,
    )

    store = _load()
    config = store.parsed()
    items = gather_items(_root(), config)
    if not items:
        console.print(
            "[yellow]No skill/agent/command components to compose into AGENTS.md.[/yellow]"
        )
        raise typer.Exit(0)
    target = output if output.is_absolute() else _root() / output

    if agent:
        if check:
            err.print(
                "[red]--check is for the deterministic mode; agent output isn't reproducible.[/red]"
            )
            raise typer.Exit(1)
        command = config.transform.command if config.transform else []
        if not command:
            err.print(
                "[red]No transform command configured.[/red] Set `transform.command` "
                "(e.g. [claude, -p]) in .agentry.yml."
            )
            raise typer.Exit(1)
        if not allow_transform:
            err.print(
                "[red]--agent needs --allow-transform[/red] (it runs your configured agent "
                f"command: [dim]{_e(' '.join(command))}[/dim])."
            )
            raise typer.Exit(1)
        console.print(f"  [dim]synthesizing via[/dim] {_e(' '.join(command))} …")
        try:
            content = run_agent(command, build_synthesis_prompt(items))
        except TransformError as exc:
            err.print(f"[red]{_e(exc)}[/red]")
            raise typer.Exit(1)
        current = target.read_text(encoding="utf-8") if target.is_file() else ""
        if current == content:
            console.print(f"[green]{_e(output)} already matches the synthesized output.[/green]")
            return
        _print_unified_diff(current, content, str(output))
        if not yes and not _confirm_write(output):
            console.print("[dim]Aborted; nothing written.[/dim]")
            raise typer.Exit(0)
    else:
        content = compose_agents_md(items)
        if check:
            current = target.read_text(encoding="utf-8") if target.is_file() else ""
            if current != content:
                err.print(
                    f"[red]{_e(output)} is out of date.[/red] Run `{prog()} emit agents-md` to refresh."
                )
                raise typer.Exit(1)
            console.print(
                f"[green]{_e(output)} is up to date[/green] ({_e(len(items))} component(s))."
            )
            return

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    console.print(
        f"[green]Wrote[/green] {_e(output)} [dim]from {_e(len(items))} component(s)[/dim]."
    )


def _trigger_memory_files(config: Config, root: Path) -> list[Path]:
    """Resolved memory-file paths (deduped, sorted) for every active target that declares one."""
    from .drivers import resolve_drivers

    drivers = resolve_drivers(config)
    seen: dict[Path, None] = {}
    for tname in sorted(config.active_targets()):
        driver = drivers.get(tname)
        mem = driver.spec.memory_file if driver else None
        if not mem:
            continue
        path = root / mem
        seen.setdefault(path, None)
    return list(seen)


@emit_app.command("triggers")
def emit_triggers(
    check: bool = typer.Option(
        False, "--check", help="Verify memory files are up to date; exit 1 if not (for CI)."
    ),
    output: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help="Write to this single file instead of fanning out to every target's memory file.",
    ),
) -> None:
    """Register a skill-trigger block into each target's memory file (CLAUDE.md, AGENTS.md, …).

    Composes one bullet per installed skill — its name mapped to its SKILL.md ``description``
    (the "use when …" trigger) — and splices it, between managed markers, into every active
    target's always-loaded instruction file. Only the marker-delimited block is written, so
    the rest of a hand-authored memory file is left untouched; refresh is idempotent. Use
    ``--check`` in CI, or ``-o PATH`` to target a single file.
    """
    from .emit import compose_triggers_block, gather_items, merge_managed_block

    config = _load().parsed()
    root = _root()
    items = [i for i in gather_items(root, config) if i.type is ComponentType.SKILL]
    if not items:
        console.print("[yellow]No skill components to register as triggers.[/yellow]")
        raise typer.Exit(0)

    block = compose_triggers_block(items)

    if output is not None:
        targets = [output if output.is_absolute() else root / output]
    else:
        targets = _trigger_memory_files(config, root)
        if not targets:
            console.print(
                "[yellow]No active target declares a memory file; nothing to register.[/yellow]"
            )
            raise typer.Exit(0)

    stale: list[Path] = []
    for path in targets:
        current = path.read_text(encoding="utf-8") if path.is_file() else ""
        try:
            desired = merge_managed_block(current, block)
        except ValueError as exc:
            err.print(f"[red]{_e(path)}: {_e(exc)}[/red]")
            raise typer.Exit(1)
        rel = path.relative_to(root) if path.is_relative_to(root) else path
        if check:
            if current != desired:
                stale.append(rel)
            continue
        if current == desired:
            console.print(f"[dim]{_e(rel)} already up to date.[/dim]")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(desired, encoding="utf-8")
        console.print(
            f"[green]Registered[/green] {_e(rel)} [dim]({_e(len(items))} skill(s))[/dim]."
        )

    if check:
        if stale:
            listed = ", ".join(str(p) for p in stale)
            err.print(
                f"[red]Out of date:[/red] {_e(listed)}. Run `{prog()} emit triggers` to refresh."
            )
            raise typer.Exit(1)
        console.print(f"[green]Triggers up to date[/green] ({_e(len(items))} skill(s)).")


# -- playbook ------------------------------------------------------------

#: Lines of a prompt step shown in the plan before it is cut (the full text is in the file).
_PLAN_PROMPT_LINES = 12


def _invoke_agentry_in_process(args: list[str]) -> int:
    """Run an agentry subcommand in this process (same version, no PATH lookup); its exit code.

    Uses only typer's own exceptions: recent typer vendors click, so ``import click`` is not
    guaranteed to work. A usage error is recognized by its ``exit_code`` + ``show()``.
    """
    command = typer.main.get_command(app)
    try:
        rv = command.main(args=args, prog_name=prog(), standalone_mode=False)
    except typer.Exit as exc:
        return int(exc.exit_code)
    except typer.Abort:
        err.print("[red]Aborted.[/red]")
        return 1
    except SystemExit as exc:
        code = exc.code
        return code if isinstance(code, int) else (0 if code is None else 1)
    except Exception as exc:  # a usage error (bad option) from the parser
        show = getattr(exc, "show", None)
        code = getattr(exc, "exit_code", None)
        if not callable(show) or not isinstance(code, int):
            raise
        show()
        return code
    return rv if isinstance(rv, int) else 0


def _print_playbook_header(prep: Prepared) -> None:
    pb = prep.playbook
    meta = pb.meta
    title = f"{meta.name} {meta.version}" if meta.version else meta.name
    console.print(f"[bold]Playbook[/bold] {_e(title)}")
    if meta.description:
        console.print(f"  {_e(meta.description)}")
    from .playbook.schema import SPEC_VERSION

    rows: list[tuple[str, str]] = [
        ("file", str(prep.path)),
        ("sha256", prep.digest),
        ("format", f"playbook: {pb.playbook} (spec v{SPEC_VERSION})"),
    ]
    rows += [(s.via, f"{s.location} (sha256 {s.digest})") for s in prep.sources]
    legal = " · ".join(x for x in (meta.license, meta.copyright) if x)
    if legal:
        rows.append(("license", legal))
    if meta.authors:
        rows.append(("authors", ", ".join(meta.authors)))
    rows += [("origin", url) for url in meta.origin]
    engine_line = prep.engine
    if prep.engine_command:
        engine_line += f"  ({' '.join(prep.engine_command)}, prompt on stdin)"
    rows.append(("engine", engine_line))
    for key, value in rows:
        console.print(f"  [dim]{key:<7}[/dim] {_e(value)}")
    for warning in prep.warnings:
        console.print(f"  [yellow]! {_e(warning)}[/yellow]")
    if pb.vars:
        masked = prep.vars.masked()
        console.print("  [dim]vars[/dim]")
        for name in pb.vars:
            origin = prep.vars.origin.get(name, "unset")
            style = "yellow" if name in prep.vars.unset else "cyan"
            console.print(
                f"    {_e(name)} = [{style}]{_e(masked[name])}[/{style}] [dim]({_e(origin)})[/dim]"
            )


def _plan_step_body(rs: RenderedStep, *, full: bool = False) -> list[str]:
    """The plan lines under one step: its command or prompt (already var-filled, masked).

    A long prompt is cut unless ``full``: a step from a URL has no local file to look it up in.
    """
    if rs.agentry is not None:
        return [f"$ {prog()} {_argv(rs.agentry)}"]
    if isinstance(rs.run, list):
        return [f"$ {_argv(rs.run)}"]
    if rs.run is not None:
        return [f"$ {line}" for line in rs.run.splitlines()]
    lines = (rs.prompt or "").strip("\n").splitlines()
    body = [f"│ {line}" for line in (lines if full else lines[:_PLAN_PROMPT_LINES])]
    if len(lines) > len(body):
        body.append(f"│ … {len(lines) - _PLAN_PROMPT_LINES} more line(s) — see the file")
    return body


def _print_playbook_plan(prep: Prepared) -> None:
    from .playbook import render_step

    _print_playbook_header(prep)
    steps = prep.playbook.steps
    console.print(
        f"\n[bold]{_e(len(steps))} step(s)[/bold] — each must exit 0 for the next to run:"
    )
    for i, step in enumerate(steps, 1):
        rs = render_step(prep, step, masked=True)
        flags = [f"cwd={rs.cwd}"] if rs.cwd not in ("", ".") else []
        if rs.timeout:
            flags.append(f"timeout={rs.timeout:g}s")
        if step.continue_on_error:
            flags.append("continue_on_error")
        extra = f" [dim]({_e(', '.join(flags))})[/dim]" if flags else ""
        console.print(f"  [cyan]{i}.[/cyan] {_e(step.label)} [dim]\\[{step.kind}][/dim]{extra}")
        for line in _plan_step_body(rs, full=step.id in prep.remote_steps):
            console.print(f"     [dim]{_e(line[:2])}[/dim]{_e(line[2:])}")
        for key, value in rs.env.items():
            console.print(f"     [dim]env {_e(key)}={_e(value)}[/dim]")


def _playbook_project() -> tuple[list[str] | None, dict[str, list[str]]]:
    """(active targets, engine profiles) from .agentry.yml; (None, {}) without a project."""
    root = _root()
    if not ConfigStore.exists(root):
        return None, {}
    try:
        cfg = _load().parsed()
    except ValueError as exc:  # pydantic's ValidationError is a ValueError
        err.print(f"[red]Cannot read .agentry.yml:[/red] {_e(exc)}")
        raise typer.Exit(1)
    return list(cfg.targets), {k: list(v.command) for k, v in cfg.engine_profiles.items()}


def _playbook_confirm(prep: Prepared, *, yes: bool, interactive: bool) -> None:
    """Return to run; exit 1 when the run is declined or cannot be confirmed."""
    if yes:
        return
    if not interactive:
        err.print(
            "[red]Not running without confirmation[/red] (no terminal to ask in). "
            "Review the plan above, then re-run with --yes."
        )
        raise typer.Exit(1)
    try:
        ok = typer.confirm(f"Run {len(prep.playbook.steps)} step(s)?", default=False)
    except (EOFError, typer.Abort):
        ok = False
    if not ok:
        err.print("[yellow]Aborted; nothing was run.[/yellow]")
        raise typer.Exit(1)


def _playbook_execute(prep: Prepared) -> None:
    from .playbook import run

    def on_step(i: int, n: int, rs: RenderedStep) -> None:
        console.print(
            f"\n[bold cyan]▶ \\[{i}/{n}][/bold cyan] {_e(rs.step.label)} [dim]({rs.step.kind})[/dim]"
        )

    def on_result(res: StepResult) -> None:
        if res.error:
            err.print(f"  [red]{_e(res.error)}[/red]")
        if res.timed_out:
            err.print("  [red]timed out[/red]")
        if res.exit_code != 0 and res.step.continue_on_error:
            err.print(
                f"  [yellow]failed (exit code {_e(res.exit_code)}); "
                "continue_on_error is set, going on[/yellow]"
            )

    def echo(line: str) -> None:
        console.out(line, end="", highlight=False)

    result = run(
        prep,
        echo=echo,
        invoke_agentry=_invoke_agentry_in_process,
        on_step=on_step,
        on_result=on_result,
    )
    total = len(prep.playbook.steps)
    if result.failed is not None:
        done = sum(1 for r in result.results if r.exit_code == 0)
        err.print(
            f"\n[red]Step '{_e(result.failed.step.id)}' failed (exit code "
            f"{_e(result.failed.exit_code)}); stopped.[/red] {done} of {total} step(s) succeeded."
        )
        raise typer.Exit(result.exit_code)
    console.print(
        f"\n[green]Playbook '{_e(prep.playbook.meta.name)}' done[/green] — {total} step(s)."
    )


@app.command(name="playbook")
def playbook_cmd(
    args: list[str] = typer.Argument(
        None,
        metavar="[ENGINE] PLAYBOOK",
        help="Optional engine (claude, …) followed by the playbook file.",
    ),
    var: list[str] = typer.Option(
        None, "--var", help="Set a variable: --var NAME=value. Repeatable."
    ),
    vars_file: Path | None = typer.Option(
        None, "--vars-file", help="YAML/JSON file of NAME: value pairs.", dir_okay=False
    ),
    no_input: bool = typer.Option(
        False,
        "--no-input",
        help="Never ask: a missing variable is an error; confirmation needs --yes.",
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Run without asking for confirmation."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Print the plan and exit; run nothing."),
) -> None:
    """Run a playbook: shell commands, agentry commands and agent prompts, in order.

    Each step must exit 0 for the next one to run. The engine (the agent CLI that runs the prompts) may be omitted when the project has exactly one active target.
    """
    from .playbook import PlaybookError, prepare
    from .playbook.template import load_vars_file, parse_assignments

    if not args or len(args) > 2:
        err.print(
            f"[red]Usage:[/red] {_e(prog())} playbook \\[ENGINE] <file>. "
            "Listing playbooks from catalogs is not available yet."
        )
        raise typer.Exit(1)
    engine, target = (args[0], args[1]) if len(args) == 2 else (None, args[0])
    if re.match(r"^[a-z][a-z0-9+.-]*://", target, re.IGNORECASE):
        err.print(
            "[red]Playbooks from URLs are not supported yet:[/red] "
            "download the file and pass its path."
        )
        raise typer.Exit(1)

    active_targets, profiles = _playbook_project()
    interactive = not no_input and _interactive()

    def ask(name: str, description: str | None, secret: bool) -> str:
        label = f"{name} ({description})" if description else name
        try:
            return str(typer.prompt(label, hide_input=secret))
        except (EOFError, typer.Abort):
            raise PlaybookError(f"no value given for {name}") from None

    def warn(message: str) -> None:
        err.print(f"  [yellow]{_e(message)}[/yellow]")

    try:
        prep = prepare(
            Path(target),
            engine=engine,
            project_dir=_root(),
            active_targets=active_targets,
            engine_profiles=profiles,
            cli_vars=parse_assignments(var),
            file_vars=load_vars_file(vars_file) if vars_file else {},
            ask=ask if interactive and not dry_run else None,
            warn=warn,
            dry_run=dry_run,
        )
    except PlaybookError as exc:
        err.print(f"[red]{_e(exc)}[/red]")
        raise typer.Exit(1)

    _print_playbook_plan(prep)
    if dry_run:
        if prep.vars.unset:
            console.print(
                f"\n[yellow]Unset variable(s): {_e(', '.join(sorted(prep.vars.unset)))}[/yellow] "
                "— a real run needs a value for each."
            )
        console.print("\n[dim]Dry run: nothing was run.[/dim]")
        raise typer.Exit(0)
    console.print()
    _playbook_confirm(prep, yes=yes, interactive=interactive)
    _playbook_execute(prep)


if __name__ == "__main__":
    app()
