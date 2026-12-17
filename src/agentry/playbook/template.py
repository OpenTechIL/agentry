"""``{{NAME}}`` variables: the static reference check, resolution, and substitution.

Deliberately plain substitution: no expressions, filters or Jinja. ``\\{{`` writes a
literal ``{{``. Every reference is checked against the declared and built-in vars before
any step runs, and every var is resolved up front, so a run never stops halfway to ask.
"""

from __future__ import annotations

import datetime as _dt
import os
import re
import sys
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .schema import Playbook, PlaybookError, Step, VarSpec

# `\{{X}}` (escaped) or `{{X}}`, with optional inner spaces: `{{ X }}`.
_REF = re.compile(r"(\\?)\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")

BUILTIN_VARS = frozenset({"ENGINE", "PROJECT_DIR", "PROJECT_NAME", "DATE", "YY_MM_DD", "OS"})

#: Environment variable prefix that supplies a var (`AGENTRY_VAR_BUNDLE_DIR=kb`).
ENV_PREFIX = "AGENTRY_VAR_"


def builtin_values(engine: str, project_dir: Path, today: _dt.date | None = None) -> dict[str, str]:
    today = today or _dt.date.today()
    return {
        "ENGINE": engine,
        "PROJECT_DIR": str(project_dir),
        "PROJECT_NAME": project_dir.name,
        "DATE": today.strftime("%Y-%m-%d"),
        "YY_MM_DD": today.strftime("%y-%m-%d"),
        "OS": "windows" if sys.platform == "win32" else "posix",
    }


def _step_texts(step: Step) -> Iterator[tuple[str, str]]:
    """Every templated string in a step, with a location label for error messages."""
    if isinstance(step.run, str):
        yield "run", step.run
    elif isinstance(step.run, list):
        for i, arg in enumerate(step.run):
            yield f"run[{i}]", arg
    for i, arg in enumerate(step.agentry or []):
        yield f"agentry[{i}]", arg
    if step.prompt is not None:
        yield "prompt", step.prompt
    if step.cwd is not None:
        yield "cwd", step.cwd
    for key, value in step.env.items():
        yield f"env.{key}", value


def references(text: str) -> list[str]:
    """Var names referenced (unescaped) in ``text``, in order."""
    return [m.group(2) for m in _REF.finditer(text) if not m.group(1)]


def check_references(pb: Playbook) -> None:
    """Fail if any ``{{X}}`` names a var that is neither declared nor built in."""
    known = set(pb.vars) | BUILTIN_VARS
    problems = []
    if pb.defaults.cwd is not None:
        problems += [("defaults.cwd", n) for n in references(pb.defaults.cwd) if n not in known]
    for step in pb.steps:
        for where, text in _step_texts(step):
            problems += [
                (f"steps.{step.id}.{where}", n) for n in references(text) if n not in known
            ]
    if problems:
        detail = "\n".join(f"  {where}: {{{{{name}}}}}" for where, name in problems)
        raise PlaybookError(
            "undeclared variable(s) — declare them under `vars:` or escape as \\{{…}}:\n" + detail
        )


def used_vars(pb: Playbook) -> set[str]:
    names: set[str] = set()
    if pb.defaults.cwd is not None:
        names.update(references(pb.defaults.cwd))
    for step in pb.steps:
        for _, text in _step_texts(step):
            names.update(references(text))
    return names


def render(text: str, values: Mapping[str, str]) -> str:
    """Substitute ``{{X}}``; turn ``\\{{X}}`` into a literal ``{{X}}``."""

    def sub(m: re.Match[str]) -> str:
        if m.group(1):
            return m.group(0)[1:]
        return values[m.group(2)]

    return _REF.sub(sub, text)


def parse_assignments(items: list[str] | None) -> dict[str, str]:
    """``["A=1", "B=x=y"]`` → ``{"A": "1", "B": "x=y"}``."""
    out: dict[str, str] = {}
    for item in items or []:
        key, sep, value = item.partition("=")
        key = key.strip()
        if not sep or not key:
            raise PlaybookError(f"--var expects KEY=VALUE, got {item!r}")
        out[key] = value
    return out


@dataclass
class ResolvedVars:
    values: dict[str, str]
    secrets: set[str] = field(default_factory=set)
    unset: set[str] = field(default_factory=set)  # only in a dry run without input
    origin: dict[str, str] = field(default_factory=dict)

    def masked(self) -> dict[str, str]:
        out = dict(self.values)
        for name in self.secrets:
            if name in out:
                out[name] = "****"
        for name in self.unset:
            out[name] = f"<unset: {name}>"
        return out


Asker = Callable[[str, str | None, bool], str]


def _lookup(
    name: str,
    spec: VarSpec,
    cli: Mapping[str, str],
    file_values: Mapping[str, str],
    environ: Mapping[str, str],
) -> tuple[str, str] | None:
    """(value, where it came from), or ``None`` when only asking could supply it."""
    if name in cli:
        return cli[name], "--var"
    if name in file_values:
        return file_values[name], "--vars-file"
    if ENV_PREFIX + name in environ:
        return environ[ENV_PREFIX + name], ENV_PREFIX + name
    if spec.default is not None:
        return spec.default, "default"
    return None


def _validated(
    name: str,
    spec: VarSpec,
    value: str | None,
    origin: str,
    ask: Asker | None,
    warn: Callable[[str], None] | None,
) -> str:
    """Ask (when ``value`` is None) and check ``pattern``; asked values are re-asked on a miss."""
    while True:
        if value is None:
            if ask is None:  # pragma: no cover - callers only pass None values with an asker
                raise PlaybookError(f"no value for variable {name}")
            value = ask(name, spec.description, spec.secret)
        if not spec.pattern or re.fullmatch(spec.pattern, value):
            return value
        if origin != "input" or ask is None:
            raise PlaybookError(
                f"variable {name} (from {origin}) does not match pattern {spec.pattern!r}"
            )
        if warn is not None:
            warn(f"{name} must match {spec.pattern!r}, try again")
        value = None


def resolve_vars(
    pb: Playbook,
    builtins: Mapping[str, str],
    *,
    cli: Mapping[str, str],
    file_values: Mapping[str, str],
    environ: Mapping[str, str] | None = None,
    ask: Asker | None = None,
    warn: Callable[[str], None] | None = None,
    allow_unset: bool = False,
) -> ResolvedVars:
    """Resolve every declared var: --var > --vars-file > AGENTRY_VAR_<KEY> > default > ask.

    ``ask`` is ``None`` when there is no interactive terminal (or ``--no-input``): a var with
    no value then is an error — unless ``allow_unset`` (a dry run), which marks it unset.
    """
    environ = os.environ if environ is None else environ
    unknown = sorted((set(cli) | set(file_values)) - set(pb.vars))
    if unknown:
        builtin = [n for n in unknown if n in BUILTIN_VARS]
        if builtin:
            raise PlaybookError(f"built-in variable(s) cannot be set: {', '.join(builtin)}")
        raise PlaybookError(
            f"unknown variable(s) for this playbook: {', '.join(unknown)} "
            f"(declared: {', '.join(sorted(pb.vars)) or 'none'})"
        )
    res = ResolvedVars(values=dict(builtins))
    missing: list[str] = []
    for name, spec in pb.vars.items():
        if spec.secret:
            res.secrets.add(name)
        found = _lookup(name, spec, cli, file_values, environ)
        if found is None and ask is None:
            missing.append(name)
            continue
        value, res.origin[name] = found if found is not None else (None, "input")
        res.values[name] = _validated(name, spec, value, res.origin[name], ask, warn)
    if missing:
        if allow_unset:
            res.unset.update(missing)
            for name in missing:
                res.values[name] = f"<unset: {name}>"
            return res
        hint = " ".join(f"--var {n}=…" for n in missing)
        raise PlaybookError(
            f"no value for variable(s): {', '.join(missing)}. "
            f"Pass {hint}, a --vars-file, or {ENV_PREFIX}<NAME> (no terminal to ask in)."
        )
    return res


def load_vars_file(path: Path) -> dict[str, str]:
    from ruamel.yaml import YAML
    from ruamel.yaml.error import YAMLError

    try:
        data = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise PlaybookError(f"vars file not found: {path}") from None
    except (OSError, UnicodeDecodeError, YAMLError) as exc:
        raise PlaybookError(f"cannot read vars file {path}: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise PlaybookError(f"vars file {path} must be a mapping of NAME: value")
    out: dict[str, str] = {}
    for key, value in data.items():
        if isinstance(value, (dict, list)) or value is None:
            raise PlaybookError(f"vars file {path}: {key} must be a plain value")
        out[str(key)] = ("true" if value else "false") if isinstance(value, bool) else str(value)
    return out
