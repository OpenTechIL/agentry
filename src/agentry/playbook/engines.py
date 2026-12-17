"""Which engine runs a playbook's prompts, and how it is invoked (data-driven).

An *engine* is an agent CLI that agentry runs headless for a ``prompt`` step. Its name is
a target name (``claude``, ``codex``, …). How to invoke it is data: a built-in table
(:data:`BUILTIN_ENGINES`) that ``engine_profiles`` in ``.agentry.yml`` overrides or extends.
The prompt is written to the CLI's **stdin** (as ``transform.command`` does), never put
into argv, so there is no length limit and no shell quoting on any OS.
"""

from __future__ import annotations

import shutil
from collections.abc import Mapping, Sequence

from .schema import PlaybookError

#: Built-in engine commands. ``acceptEdits`` lets Claude write files headless without
#: granting unrestricted shell; widen it per project with ``engine_profiles``.
BUILTIN_ENGINES: dict[str, list[str]] = {
    "claude": ["claude", "-p", "--permission-mode", "acceptEdits"],
}


def choose_engine(explicit: str | None, active_targets: Sequence[str] | None) -> str:
    """Pick the engine name.

    - given explicitly: use it (it need not be an active target);
    - otherwise the project's single active target;
    - several active targets, or no project: an error that says what to pass.
    """
    if explicit:
        return explicit
    if active_targets is None:
        raise PlaybookError(
            "no .agentry.yml here, so the engine cannot be inferred: name it, "
            "e.g. `agentry playbook claude <file>`"
        )
    targets = list(dict.fromkeys(active_targets))
    if len(targets) == 1:
        return targets[0]
    if not targets:
        raise PlaybookError(
            "the project has no active target: name the engine, e.g. `agentry playbook claude <file>`"
        )
    raise PlaybookError(
        f"several targets are active ({', '.join(targets)}): name one, "
        f"e.g. `agentry playbook {targets[0]} <file>`"
    )


def engine_command(engine: str, profiles: Mapping[str, Sequence[str]] | None = None) -> list[str]:
    """The argv that runs ``engine`` headless (prompt on stdin)."""
    profiles = profiles or {}
    command = list(profiles.get(engine) or BUILTIN_ENGINES.get(engine) or [])
    if not command:
        known = sorted(set(BUILTIN_ENGINES) | set(profiles))
        raise PlaybookError(
            f"no engine profile for '{engine}' (known: {', '.join(known)}). Define one in "
            f".agentry.yml:\n  engine_profiles:\n    {engine}:\n      command: [<cli>, <args>…]"
            "   # the prompt is sent on stdin"
        )
    return command


def check_engine_available(command: Sequence[str]) -> None:
    if shutil.which(command[0]) is None:
        raise PlaybookError(
            f"engine command '{command[0]}' was not found on PATH — install it, or point "
            "engine_profiles.<engine>.command at it in .agentry.yml"
        )
