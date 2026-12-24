"""Prepare (validate everything up front) and run a playbook, step by step.

``prepare`` does all checks that can fail before anything executes: the file, the format
and agentry version, every ``{{X}}`` reference, every var value, the engine. ``run`` then
executes the steps in order and stops at the first one whose exit code is not 0 — exit
code 0 is the only success signal, for prompt steps too (no LLM verification).
"""

from __future__ import annotations

import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .. import __version__
from .compose import Source, load_composed
from .engines import check_engine_available, choose_engine, engine_command
from .schema import Playbook, PlaybookError, Step, parse_duration
from .template import (
    Asker,
    ResolvedVars,
    builtin_values,
    check_references,
    render,
    resolve_vars,
)

#: Exit code reported for a step that ran past its timeout (the coreutils `timeout` value).
TIMEOUT_EXIT = 124

_SPEC = re.compile(r"^\s*(>=|<=|==|!=|>|<)\s*([0-9]+(?:\.[0-9]+)*)\s*$")


def _version_tuple(version: str) -> tuple[int, ...]:
    m = re.match(r"^\s*v?([0-9]+(?:\.[0-9]+)*)", version)
    if not m:
        raise ValueError(f"not a version: {version!r}")
    parts = [int(p) for p in m.group(1).split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def version_satisfies(version: str, spec: str) -> bool:
    """``"0.4.1"`` against ``">=0.4,<1"``. Supports ``>= <= > < == !=``, comma = AND."""
    have = _version_tuple(version)
    for clause in spec.split(","):
        if not clause.strip():
            continue
        m = _SPEC.match(clause)
        if not m:
            raise PlaybookError(
                f'requires.agentry: cannot read {clause.strip()!r} (use e.g. ">=0.4,<1")'
            )
        op, want = m.group(1), _version_tuple(m.group(2))
        ok = {
            ">=": have >= want,
            "<=": have <= want,
            ">": have > want,
            "<": have < want,
            "==": have == want,
            "!=": have != want,
        }[op]
        if not ok:
            return False
    return True


def bat_script(command: str) -> str:
    """A ``.bat`` body that runs ``command``'s lines and stops at the first failing one.

    Plain batch files keep going after an error, but a playbook step must stop. After each
    top-level line (not inside a ``( … )`` block, not continued with ``^``) agentry adds
    ``if errorlevel 1 exit /b %errorlevel%`` — that line is parsed after the previous one
    ran, so ``%errorlevel%`` holds its exit code. ``chcp 65001`` makes UTF-8 text (e.g.
    Hebrew paths) survive.
    """
    out = ["@echo off", "chcp 65001 >nul"]
    depth = 0
    for line in command.splitlines():
        out.append(line)
        stripped = line.strip()
        if not stripped:
            continue
        low = stripped.lower()
        if stripped.startswith(")"):
            depth = max(0, depth - 1)
        if stripped.endswith("("):
            depth += 1
        if (
            depth
            or stripped.endswith("^")
            or low.startswith(("rem ", "::", "@rem "))
            or low == "rem"
        ):
            continue
        out.append("if errorlevel 1 exit /b %errorlevel%")
    return "\r\n".join(out) + "\r\n"


@dataclass
class Prepared:
    path: Path
    digest: str
    playbook: Playbook
    engine: str
    engine_command: list[str] | None  # None when the playbook has no prompt step
    vars: ResolvedVars
    project_dir: Path
    warnings: list[str] = field(default_factory=list)
    sources: list[Source] = field(default_factory=list)  # playbooks it extends or includes
    remote_steps: set[str] = field(default_factory=set)  # ids of steps that came from a URL


def prepare(
    path: Path,
    *,
    engine: str | None,
    project_dir: Path,
    active_targets: Sequence[str] | None,
    engine_profiles: Mapping[str, Sequence[str]] | None,
    cli_vars: Mapping[str, str],
    file_vars: Mapping[str, str],
    ask: Asker | None,
    warn: Callable[[str], None] | None = None,
    dry_run: bool = False,
    environ: Mapping[str, str] | None = None,
) -> Prepared:
    composed = load_composed(path)
    pb = composed.playbook
    warnings: list[str] = []
    if pb.requires.agentry and not version_satisfies(__version__, pb.requires.agentry):
        raise PlaybookError(
            f"this playbook requires agentry {pb.requires.agentry}; you have {__version__}"
        )
    for location, requires in composed.included_requires:
        if requires.agentry and not version_satisfies(__version__, requires.agentry):
            raise PlaybookError(
                f"{location} requires agentry {requires.agentry}; you have {__version__}"
            )
    warnings += [
        f"{s.location} was fetched over plain http; anyone on the network could change it"
        for s in composed.sources
        if s.location.lower().startswith("http:")
    ]
    check_references(pb)
    chosen = choose_engine(engine, active_targets)
    if pb.requires.engines and chosen not in pb.requires.engines:
        warnings.append(
            f"engine '{chosen}' is not one this playbook was tested with "
            f"({', '.join(pb.requires.engines)})"
        )
    warnings += [
        f"engine '{chosen}' is not one {location} was tested with ({', '.join(req.engines)})"
        for location, req in composed.included_requires
        if req.engines and chosen not in req.engines
    ]
    command: list[str] | None = None
    if any(s.kind == "prompt" for s in pb.steps):
        command = engine_command(chosen, engine_profiles)
        if not dry_run:
            check_engine_available(command)
    resolved = resolve_vars(
        pb,
        builtin_values(chosen, project_dir),
        cli=cli_vars,
        file_values=file_vars,
        environ=environ,
        ask=ask,
        warn=warn,
        allow_unset=dry_run,
    )
    return Prepared(
        path,
        composed.digest,
        pb,
        chosen,
        command,
        resolved,
        project_dir,
        warnings,
        composed.sources,
        composed.remote_steps,
    )


@dataclass
class RenderedStep:
    step: Step
    run: str | list[str] | None
    agentry: list[str] | None
    prompt: str | None
    cwd: str
    env: dict[str, str]
    timeout: float | None


def render_step(prep: Prepared, step: Step, *, masked: bool = False) -> RenderedStep:
    values = prep.vars.masked() if masked else prep.vars.values
    pb = prep.playbook

    def r(text: str) -> str:
        return render(text, values)

    run: str | list[str] | None
    if isinstance(step.run, list):
        run = [r(a) for a in step.run]
    elif step.run is not None:
        run = r(step.run)
    else:
        run = None
    cwd = step.cwd if step.cwd is not None else (pb.defaults.cwd or ".")
    timeout = parse_duration(step.timeout if step.timeout is not None else pb.defaults.timeout)
    return RenderedStep(
        step=step,
        run=run,
        agentry=[r(a) for a in step.agentry] if step.agentry is not None else None,
        prompt=r(step.prompt) if step.prompt is not None else None,
        cwd=r(cwd),
        env={k: r(v) for k, v in step.env.items()},
        timeout=timeout,
    )


@dataclass
class StepResult:
    step: Step
    exit_code: int
    timed_out: bool = False
    error: str | None = None  # agentry-side failure (missing cwd, command not found, …)


@dataclass
class RunResult:
    results: list[StepResult]
    failed: StepResult | None

    @property
    def exit_code(self) -> int:
        if self.failed is None:
            return 0
        code = self.failed.exit_code
        return code if 0 < code < 256 else 1


Echo = Callable[[str], None]
InvokeAgentry = Callable[[list[str]], int]
OnStep = Callable[[int, int, RenderedStep], None]


def _stream(
    argv: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    timeout: float | None,
    echo: Echo,
    stdin_text: str | None = None,
) -> tuple[int, bool]:
    """Run ``argv``, echo its combined output live, return (exit code, timed out)."""
    proc = subprocess.Popen(  # noqa: S603 — argv list, no shell
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        # Binary pipes: the prompt goes in as exact UTF-8 bytes (a text-mode pipe would turn
        # \n into \r\n on Windows); output is decoded below.
        bufsize=0,
    )
    timed_out = threading.Event()

    def _kill() -> None:
        timed_out.set()
        proc.kill()

    timer = threading.Timer(timeout, _kill) if timeout else None
    writer = None
    if stdin_text is not None:
        pipe = proc.stdin
        if pipe is None:  # pragma: no cover - Popen always creates it for stdin=PIPE
            raise RuntimeError("no stdin pipe")

        def _write() -> None:
            try:
                pipe.write(stdin_text.encode("utf-8"))
            except (BrokenPipeError, OSError):
                pass  # the engine exited early; its exit code tells the story
            finally:
                with contextlib.suppress(OSError):
                    pipe.close()

        writer = threading.Thread(target=_write, daemon=True)
        writer.start()
    if timer:
        timer.start()
    try:
        if proc.stdout is not None:
            for line in io.TextIOWrapper(proc.stdout, encoding="utf-8", errors="replace"):
                echo(line)
        code = proc.wait()
    finally:
        if timer:
            timer.cancel()
        if writer:
            writer.join(timeout=5)
    return (TIMEOUT_EXIT if timed_out.is_set() else code), timed_out.is_set()


def _resolve_exe(argv: list[str], env: Mapping[str, str]) -> list[str]:
    # On Windows CreateProcess does not apply PATHEXT (`npm` → `npm.cmd`); resolve it here.
    found = shutil.which(argv[0], path=env.get("PATH"))
    return [found or argv[0], *argv[1:]]


def _execute(
    prep: Prepared, rs: RenderedStep, *, echo: Echo, invoke_agentry: InvokeAgentry
) -> StepResult:
    step = rs.step
    cwd = (prep.project_dir / rs.cwd).resolve() if not Path(rs.cwd).is_absolute() else Path(rs.cwd)
    if not cwd.is_dir():
        return StepResult(step, 1, error=f"working directory does not exist: {cwd}")
    env = {**os.environ, **rs.env}

    if rs.agentry is not None:
        saved_cwd = Path.cwd()
        saved_env = {k: os.environ.get(k) for k in rs.env}
        try:
            os.chdir(cwd)
            os.environ.update(rs.env)
            return StepResult(step, invoke_agentry(list(rs.agentry)))
        finally:
            os.chdir(saved_cwd)
            for k, v in saved_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    try:
        if rs.prompt is not None:
            if prep.engine_command is None:  # pragma: no cover - prepare() sets it
                raise RuntimeError("prompt step without an engine command")
            argv = _resolve_exe(prep.engine_command, env)
            code, to = _stream(
                argv, cwd=cwd, env=env, timeout=rs.timeout, echo=echo, stdin_text=rs.prompt
            )
            return StepResult(step, code, timed_out=to)
        if isinstance(rs.run, list):
            code, to = _stream(
                _resolve_exe(rs.run, env), cwd=cwd, env=env, timeout=rs.timeout, echo=echo
            )
            return StepResult(step, code, timed_out=to)
        if not isinstance(rs.run, str):  # pragma: no cover - a step has exactly one kind
            raise RuntimeError(f"step {step.id} has nothing to run")
        if sys.platform == "win32":
            return _run_bat(step, rs.run, cwd=cwd, env=env, timeout=rs.timeout, echo=echo)
        code, to = _stream(
            ["sh", "-e", "-c", rs.run], cwd=cwd, env=env, timeout=rs.timeout, echo=echo
        )
        return StepResult(step, code, timed_out=to)
    except FileNotFoundError as exc:
        return StepResult(step, 127, error=f"command not found: {exc.filename or exc}")
    except OSError as exc:
        return StepResult(step, 126, error=f"cannot run the step: {exc}")


def _run_bat(
    step: Step, command: str, *, cwd: Path, env: dict[str, str], timeout: float | None, echo: Echo
) -> StepResult:  # pragma: no cover - exercised on the Windows CI runners
    fd, name = tempfile.mkstemp(prefix=f"agentry-{step.id}-", suffix=".bat")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(bat_script(command))
        comspec = env.get("COMSPEC") or "cmd.exe"
        code, to = _stream(
            [comspec, "/d", "/c", name], cwd=cwd, env=env, timeout=timeout, echo=echo
        )
        return StepResult(step, code, timed_out=to)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(name)


def run(
    prep: Prepared,
    *,
    echo: Echo,
    invoke_agentry: InvokeAgentry,
    on_step: OnStep | None = None,
    on_result: Callable[[StepResult], None] | None = None,
) -> RunResult:
    results: list[StepResult] = []
    steps = prep.playbook.steps
    for i, step in enumerate(steps, 1):
        rs = render_step(prep, step)
        if on_step:
            on_step(i, len(steps), rs)
        res = _execute(prep, rs, echo=echo, invoke_agentry=invoke_agentry)
        results.append(res)
        if on_result:
            on_result(res)
        if res.exit_code != 0 and not step.continue_on_error:
            return RunResult(results, res)
    return RunResult(results, None)
