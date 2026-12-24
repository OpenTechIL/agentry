"""Build one runnable playbook out of several files: ``meta.extend`` and ``include:`` steps.

Everything is read and expanded *before* anything runs, so the plan the user confirms lists
every step that will run, and what runs is exactly what was read (nothing is fetched twice).

* ``extend``: the other playbook is the base. Its steps come first and this file's steps are
  appended. Every other key this file sets overrides the base's.
* ``include``: the step is replaced by the other playbook's steps, with ids prefixed by the
  include step's id. The including playbook's vars override the included one's.

References are file paths or http(s) URLs, relative to the file that contains them. A playbook
that came from a URL can only reference URLs: it must not read files on this machine.
"""

from __future__ import annotations

import http.client
import re
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from pydantic import ValidationError

from ..registry import FETCH_TIMEOUT, _is_url, _normalize_url, _ssl_context
from .schema import (
    Playbook,
    PlaybookError,
    Requires,
    Step,
    _format_validation,
    load_playbook,
    parse_playbook,
)

#: Hard cap on a fetched playbook. It is a hand-written YAML file.
MAX_PLAYBOOK_BYTES = 1024 * 1024

#: Most playbooks one run may pull in. Stops include trees that grow without a cycle.
MAX_PLAYBOOKS = 50

_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*://", re.IGNORECASE)


@dataclass(frozen=True)
class Source:
    """One file the playbook was built from."""

    location: str  # absolute path or URL
    digest: str
    via: str  # "file" (the one the user named), "extend" or "include"

    @property
    def remote(self) -> bool:
        return _is_url(self.location)


@dataclass
class Composed:
    playbook: Playbook  # no `extend`, no `include` steps
    digest: str  # sha256 of the file the user named
    sources: list[Source] = field(default_factory=list)  # the other files, in load order
    included_requires: list[tuple[str, Requires]] = field(default_factory=list)
    remote_steps: set[str] = field(default_factory=set)  # ids of steps that came from a URL


@dataclass
class _Part:
    """A playbook with its references resolved, before the final validation."""

    data: dict[str, Any]  # every key but `steps`, only what the files actually set
    steps: list[tuple[Step, Source]]
    requires: list[tuple[str, Requires]]  # of included playbooks


def fetch_playbook(url: str) -> tuple[bytes, str]:
    """GET ``url``; returns the body and the final URL (after redirects)."""
    # S310: callers only pass http(s) URLs, and the scheme is re-checked after redirects.
    req = urllib.request.Request(url, headers={"User-Agent": "agentry"})  # noqa: S310
    try:
        with urllib.request.urlopen(  # noqa: S310
            req, timeout=FETCH_TIMEOUT, context=_ssl_context()
        ) as resp:
            final = getattr(resp, "url", url) or url
            downgraded = url.lower().startswith("https:") and not final.lower().startswith("https:")
            if not _is_url(final) or downgraded:
                raise PlaybookError(f"cannot fetch playbook {url}: refused redirect to {final}")
            body = resp.read(MAX_PLAYBOOK_BYTES + 1)
    except (OSError, ValueError, http.client.HTTPException) as exc:
        if isinstance(exc, PlaybookError):
            raise
        raise PlaybookError(f"cannot fetch playbook {url}: {exc}") from exc
    if len(body) > MAX_PLAYBOOK_BYTES:
        raise PlaybookError(f"cannot fetch playbook {url}: larger than 1 MiB")
    if body.lstrip()[:1] == b"<":
        raise PlaybookError(f"{url} is a web page, not a playbook; use the raw file URL")
    return body, final


def resolve_reference(ref: str, base: str) -> str:
    """``ref`` as written in the playbook at ``base`` → an absolute path or URL."""
    if _SCHEME.match(ref):
        if not _is_url(ref):
            raise PlaybookError(f"{base}: cannot load {ref!r} (use a file path or an http(s) URL)")
        return _normalize_url(ref)
    if _is_url(base):
        joined = urljoin(base, ref)
        if not _is_url(joined):
            raise PlaybookError(f"{base}: a playbook from a URL cannot load the local file {ref!r}")
        return joined
    path = Path(ref).expanduser()
    return str((path if path.is_absolute() else Path(base).parent / path).resolve())


def _merge(base: Mapping[str, Any], over: Mapping[str, Any]) -> dict[str, Any]:
    """``over`` on top of ``base``: mappings merge key by key, anything else is replaced."""
    out = dict(base)
    for key, value in over.items():
        current = out.get(key)
        if isinstance(value, dict) and isinstance(current, dict):
            out[key] = _merge(current, value)
        else:
            out[key] = value
    return out


class _Composer:
    def __init__(self) -> None:
        self.sources: list[Source] = []
        self._cache: dict[str, tuple[Playbook, str, str]] = {}
        self._loads = 0

    def _read(self, location: str) -> tuple[Playbook, str, str]:
        """(model, sha256, location its own references are relative to)."""
        if location not in self._cache:
            if _is_url(location):
                raw, final = fetch_playbook(location)
                self._cache[location] = (*parse_playbook(raw, location), final)
            else:
                self._cache[location] = (*load_playbook(Path(location)), location)
        return self._cache[location]

    def load(self, location: str, via: str, stack: tuple[str, ...] = ()) -> _Part:
        if location in stack:
            chain = "\n  → ".join([*stack[stack.index(location) :], location])
            raise PlaybookError(f"playbooks extend or include each other in a loop:\n  {chain}")
        self._loads += 1
        if self._loads > MAX_PLAYBOOKS:
            raise PlaybookError(f"too many extended/included playbooks (limit {MAX_PLAYBOOKS})")
        pb, digest, base = self._read(location)
        source = Source(location, digest, via)
        if all(s.location != location for s in self.sources):
            self.sources.append(source)
        stack = (*stack, location)

        data = pb.model_dump(exclude_unset=True, exclude={"steps": True, "meta": {"extend"}})
        steps: list[tuple[Step, Source]] = []
        requires: list[tuple[str, Requires]] = []
        if pb.meta.extend is not None:
            parent = self._follow(pb.meta.extend, base, "extend", f"extended by {location}", stack)
            data = _merge(parent.data, data)
            steps += parent.steps
            requires += parent.requires
        for step in pb.steps:
            if step.include is None:
                steps.append((step, source))
                continue
            by = f"included by step '{step.id}' in {location}"
            child = self._follow(step.include, base, "include", by, stack)
            data["vars"] = _merge(child.data.get("vars", {}), data.get("vars", {}))
            steps += _included_steps(step.id, child)
            where = resolve_reference(step.include, base)
            requires.append((where, Requires.model_validate(child.data.get("requires", {}))))
            requires += child.requires
        return _Part(data, steps, requires)

    def _follow(self, ref: str, base: str, via: str, by: str, stack: tuple[str, ...]) -> _Part:
        location = resolve_reference(ref, base)
        try:
            self._read(location)
        except PlaybookError as exc:
            raise PlaybookError(f"{exc}\n({by})") from exc
        return self.load(location, via, stack)


def _included_steps(prefix: str, child: _Part) -> list[tuple[Step, Source]]:
    """The child's steps, ids prefixed, with the child's own `defaults` written into them."""
    defaults = child.data.get("defaults", {})
    out = []
    for step, source in child.steps:
        update: dict[str, Any] = {"id": f"{prefix}.{step.id}"}
        for key in ("cwd", "timeout"):
            if getattr(step, key) is None and defaults.get(key) is not None:
                update[key] = defaults[key]
        out.append((step.model_copy(update=update), source))
    return out


def load_composed(path: Path) -> Composed:
    """Load ``path`` and everything it extends or includes into one flat playbook."""
    composer = _Composer()
    part = composer.load(str(path.resolve()), "file")
    root, *others = composer.sources
    try:
        pb = Playbook.model_validate({**part.data, "steps": [s for s, _ in part.steps]})
    except ValidationError as exc:
        raise PlaybookError(
            f"{path} is not a valid playbook after extend/include:\n{_format_validation(exc)}"
        ) from exc
    return Composed(
        playbook=pb,
        digest=root.digest,
        sources=others,
        included_requires=part.requires,
        remote_steps={step.id for step, source in part.steps if source.remote},
    )
