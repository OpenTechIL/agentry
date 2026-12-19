"""The playbook file format (``playbook: 1``): pydantic models + loading.

A playbook is YAML (JSON is valid YAML too). Every model forbids unknown keys, so a typo
such as ``promt:`` is a load error, not a step that silently does nothing. The format
version is the integer ``playbook:`` key; a file with a newer version is refused.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

#: The playbook format versions this agentry understands.
SUPPORTED_FORMATS = (1,)

#: The published spec this code implements: ``docs/spec/playbook/v<SPEC_VERSION>.md``.
#: Never edit a published spec file; a format change gets a new version file (see the
#: spec index). ``tests/test_playbook_spec.py`` keeps this, the file and the models in step.
SPEC_VERSION = "1.0.0"

VAR_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
STEP_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_DURATION = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([smh]?)\s*$")


class PlaybookError(ValueError):
    """A playbook that cannot be loaded, validated or run. The message is user-facing."""


def parse_duration(value: str | int | float | None) -> float | None:
    """``"90"``, ``90``, ``"30s"``, ``"15m"``, ``"1h"`` → seconds. ``None`` stays ``None``."""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        seconds = float(value)
    else:
        m = _DURATION.match(str(value))
        if not m:
            raise ValueError(f"invalid duration {value!r} (use e.g. 90, 30s, 15m, 1h)")
        seconds = float(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600}[m.group(2)]
    if seconds <= 0:
        raise ValueError(f"duration must be positive, got {value!r}")
    return seconds


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Requires(_Strict):
    agentry: str | None = None  # e.g. ">=0.4,<1"
    engines: list[str] = Field(default_factory=list)


class Meta(_Strict):
    name: str
    version: str | None = None
    description: str | None = None
    authors: list[str] = Field(default_factory=list)
    license: str | None = None
    copyright: str | None = None
    homepage: str | None = None
    origin: list[str] = Field(default_factory=list)


class VarSpec(_Strict):
    description: str | None = None
    default: str | None = None
    pattern: str | None = None
    secret: bool = False

    @field_validator("default", mode="before")
    @classmethod
    def _stringify(cls, v: Any) -> Any:
        # `default: 3` or `default: true` in YAML: a var is always text.
        if v is None or isinstance(v, str):
            return v
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, (int, float)):
            return str(v)
        return v

    @field_validator("pattern")
    @classmethod
    def _compiles(cls, v: str | None) -> str | None:
        if v is not None:
            try:
                re.compile(v)
            except re.error as exc:
                raise ValueError(f"invalid regex {v!r}: {exc}") from exc
        return v


class Defaults(_Strict):
    timeout: str | int | float | None = None
    cwd: str | None = None

    @field_validator("timeout")
    @classmethod
    def _duration(cls, v: str | int | float | None) -> str | int | float | None:
        parse_duration(v)
        return v


class Step(_Strict):
    id: str
    name: str | None = None
    # Exactly one of the three kinds.
    run: str | list[str] | None = None
    agentry: list[str] | None = None
    prompt: str | None = None
    cwd: str | None = None
    env: dict[str, str] = Field(default_factory=dict)
    timeout: str | int | float | None = None
    continue_on_error: bool = False

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not STEP_ID.match(v):
            raise ValueError(f"invalid step id {v!r} (letters, digits, '_', '-', '.')")
        return v

    @field_validator("timeout")
    @classmethod
    def _duration(cls, v: str | int | float | None) -> str | int | float | None:
        parse_duration(v)
        return v

    @field_validator("run", "agentry", mode="before")
    @classmethod
    def _argv_items_are_text(cls, v: Any) -> Any:
        # `run: [sleep, 1]` — YAML makes 1 an int; argv items are always strings.
        if isinstance(v, list):
            return [
                str(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else x for x in v
            ]
        return v

    @field_validator("env", mode="before")
    @classmethod
    def _env_values_are_text(cls, v: Any) -> Any:
        if isinstance(v, dict):
            return {
                k: (str(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else x)
                for k, x in v.items()
            }
        return v

    @model_validator(mode="after")
    def _one_kind(self) -> Step:
        kinds = [k for k in ("run", "agentry", "prompt") if getattr(self, k) is not None]
        if len(kinds) != 1:
            got = ", ".join(kinds) if kinds else "none"
            raise ValueError(f"a step needs exactly one of run / agentry / prompt (got: {got})")
        if isinstance(self.run, list) and not self.run:
            raise ValueError("run: an argv list must not be empty")
        if isinstance(self.run, str) and not self.run.strip():
            raise ValueError("run: the command must not be empty")
        if self.agentry is not None and not self.agentry:
            raise ValueError("agentry: give at least one argument, e.g. [add, use-agentry]")
        if self.agentry and self.agentry[0] == "playbook":
            raise ValueError("agentry: a playbook cannot run another playbook")
        if self.prompt is not None and not self.prompt.strip():
            raise ValueError("prompt: the prompt text must not be empty")
        return self

    @property
    def kind(self) -> str:
        if self.run is not None:
            return "run"
        if self.agentry is not None:
            return "agentry"
        return "prompt"

    @property
    def label(self) -> str:
        return f"{self.id} — {self.name}" if self.name else self.id


class Playbook(_Strict):
    playbook: int
    requires: Requires = Field(default_factory=Requires)
    meta: Meta
    vars: dict[str, VarSpec] = Field(default_factory=dict)
    defaults: Defaults = Field(default_factory=Defaults)
    steps: list[Step]

    @field_validator("playbook")
    @classmethod
    def _format(cls, v: int) -> int:
        if v not in SUPPORTED_FORMATS:
            raise ValueError(
                f"playbook format {v} is not supported by this agentry "
                f"(supported: {', '.join(map(str, SUPPORTED_FORMATS))}); upgrade agentry"
            )
        return v

    @field_validator("vars", mode="before")
    @classmethod
    def _empty_var_spec(cls, v: Any) -> Any:
        # `vars: {NAME: }` — a var with no options at all is still a (required) declaration.
        if isinstance(v, dict):
            return {k: ({} if spec is None else spec) for k, spec in v.items()}
        return v

    @field_validator("vars")
    @classmethod
    def _var_names(cls, v: dict[str, VarSpec]) -> dict[str, VarSpec]:
        from .template import BUILTIN_VARS

        for name in v:
            if not VAR_NAME.match(name):
                raise ValueError(f"invalid var name {name!r} (use UPPER_SNAKE_CASE)")
            if name in BUILTIN_VARS:
                raise ValueError(f"var {name!r} is built in and cannot be declared")
        return v

    @field_validator("steps")
    @classmethod
    def _steps(cls, v: list[Step]) -> list[Step]:
        if not v:
            raise ValueError("a playbook needs at least one step")
        seen: set[str] = set()
        for step in v:
            if step.id in seen:
                raise ValueError(f"duplicate step id {step.id!r}")
            seen.add(step.id)
        return v


def _format_validation(exc: ValidationError) -> str:
    lines = []
    for e in exc.errors():
        loc = ".".join(str(p) for p in e["loc"]) or "<root>"
        msg = e["msg"]
        if e["type"] == "extra_forbidden":
            msg = "unknown key"
        lines.append(f"  {loc}: {msg.removeprefix('Value error, ')}")
    return "\n".join(lines)


def load_playbook(path: Path) -> tuple[Playbook, str]:
    """Read and validate a playbook file. Returns the model and the file's sha256 (hex)."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise PlaybookError(f"playbook file not found: {path}") from None
    except OSError as exc:
        raise PlaybookError(f"cannot read playbook {path}: {exc}") from exc
    digest = hashlib.sha256(raw).hexdigest()
    try:
        data = YAML(typ="safe").load(raw.decode("utf-8"))
    except UnicodeDecodeError:
        raise PlaybookError(f"{path} is not UTF-8 text") from None
    except YAMLError as exc:
        raise PlaybookError(f"{path} is not valid YAML/JSON:\n{exc}") from exc
    if not isinstance(data, dict):
        raise PlaybookError(
            f"{path}: a playbook must be a mapping with `playbook:`, `meta:` and `steps:`"
        )
    if "playbook" not in data:
        raise PlaybookError(f"{path}: missing `playbook:` (the format version, e.g. `playbook: 1`)")
    try:
        return Playbook.model_validate(data), digest
    except ValidationError as exc:
        raise PlaybookError(f"{path} is not a valid playbook:\n{_format_validation(exc)}") from exc
