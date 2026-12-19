# FAQ

## Is agentry an agent, or a runtime?

Neither — it's a *package manager*. It installs the skills, agents, commands, tools, hooks
and MCP servers your agents read, then gets out of the way. Nothing of it runs while your
agents do, and it embeds no model and no API key.

## Do I need Python to use it?

No. The [standalone binary](install.md) has no Python dependency at all. The `uv` / `pipx`
routes are a convenience for Python users, not a requirement.

## Can I `pip install agentry` from PyPI?

No — there's no PyPI package, because that name belongs to an unrelated project. Use the
binary installer, a package manager, or install from git with
`uv tool install git+https://github.com/OpenTechIL/agentry`.

## Will agentry overwrite my hand-edited `.mcp.json` or `settings.json`?

No. A config merge writes only the entries it owns and leaves your entries and key order
untouched (a JSON file with comments is skipped with a warning, never rewritten); a symlink
install refuses to clobber a real file; and `agentry remove`
reverses cleanly. These are [CI-enforced guarantees](https://github.com/OpenTechIL/agentry/blob/main/tests/test_guarantees.py) — see
[Safe by construction](how-it-works.md#safe-by-construction).

## What gets committed to git — symlinks or files?

Symlinks by default, because components live-update from the git-ignored `.agentry/` store,
so one edit is seen by every agent instantly. To commit real files instead, override that
component type's rule with `strategy: copy` under `target_profiles` — see the
[configuration reference](config-reference.md#target_profiles).

## Do I have to commit `.agentry.lock`?

Yes — commit both `.agentry.yml` and `.agentry.lock`, exactly as you'd commit
`package-lock.json`. The lock is what makes a teammate's or CI's install identical to
yours. `.agentry/` is the download cache and should stay git-ignored.

## How do I support an agent that isn't built in?

Define it under `target_profiles` in `.agentry.yml` — no fork, no plugin, no code (see
[How install works](how-it-works.md#how-install-works)). To reuse someone else's definition instead, run
`agentry target add <name>`.

## Does agentry ever run arbitrary code?

Only for opt-in `generate` installers — skills that build themselves via their own CLI —
and only when you pass `--allow-run` or have granted `agentry trust <source>`. That trust
is pinned to the source's exact commit and is revoked automatically if the source moves.

## How do I use it in CI?

Commit `.agentry.lock` and run `agentry sync --frozen`. It installs strictly from the lock
and fails on anything unpinned or drifted, so CI is deterministic. Adding
`agentry doctor --strict` catches configuration problems early.

## How is this different from git submodules or just copying files?

agentry adds what a copy or a submodule can't: commit **pinning**, **transitive**
dependency resolution, **fanout** into every tool's native layout at once, and
**reversible** installs that never clobber your edits. See
[Isn't `AGENTS.md` enough?](how-it-works.md#isnt-agentsmd-enough) for the longer answer.

## Does it work on Windows?

Yes — `install.ps1` installs the Windows binary. One caveat: the default install style is a
**symlink**, and Windows only allows unprivileged symlink creation with
[Developer Mode](https://learn.microsoft.com/en-us/windows/apps/get-started/enable-your-device-for-development)
enabled. Without it, `sync` fails when creating links — so enable Developer Mode, run as
administrator, or switch the affected types to `strategy: copy`. See
[Troubleshooting](troubleshooting.md#sync-fails-creating-symlinks-on-windows).

## Why does agentry say it can't find `.agentry.yml`?

It reads config from the directory you're in and doesn't search upwards, so run it from
your project root. This is the most common first-run surprise —
[Troubleshooting](troubleshooting.md#no-agentryyml-found-in-dir) has the details.

Not answered here? See [Troubleshooting](troubleshooting.md).
