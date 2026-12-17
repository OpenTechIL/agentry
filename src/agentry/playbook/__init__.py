"""Playbooks: run an ordered list of commands, agentry subcommands and agent prompts.

``agentry playbook [engine] <file>`` — see ``docs/playbooks.md`` for the file format and
``docs/architecture.md`` for where this sits. A playbook is not a component: it installs
nothing itself and never touches ``.agentry.yml``/``.agentry.lock`` except through the
agentry commands its steps run.
"""

from .runner import Prepared, RunResult, StepResult, bat_script, prepare, render_step, run
from .schema import Playbook, PlaybookError, Step, load_playbook

__all__ = [
    "Playbook",
    "PlaybookError",
    "Prepared",
    "RunResult",
    "Step",
    "StepResult",
    "bat_script",
    "load_playbook",
    "prepare",
    "render_step",
    "run",
]
