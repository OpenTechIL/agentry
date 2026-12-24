# agentry

[![CI](https://github.com/OpenTechIL/agentry/actions/workflows/ci.yml/badge.svg)](https://github.com/OpenTechIL/agentry/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![Code style: ruff](https://img.shields.io/badge/code%20style-ruff-261230.svg)](https://github.com/astral-sh/ruff)
[![Latest release](https://img.shields.io/github/v/release/OpenTechIL/agentry?sort=semver)](https://github.com/OpenTechIL/agentry/releases/latest)
[![Docs](https://img.shields.io/badge/docs-opentechil.github.io-22D3EE.svg)](https://opentechil.github.io/agentry/)

**A package manager for the files your AI coding agents read.**

Claude Code, Cursor, Copilot, Gemini CLI and the rest each keep skills, subagents, slash
commands, hooks and MCP servers in their own folder (`.claude/`, `.cursor/`, `.gemini/`, …).
agentry does for those files what `npm` does for JavaScript libraries: **declare what you want
in one file, and one command installs it into every tool you use**, pinned to an exact commit
and removable without a trace.

```bash
agentry init --target claude      # set up this project
agentry add caveman               # install a skill pack by name
```

The skills are now live in `.claude/`. `agentry remove` takes them back out.

---

**Contents:** [Why](#why) · [Install](#install) · [Quickstart](#quickstart) ·
[Skills](#skills) · [Playbooks](#playbooks) · [Commands](#commands) ·
[Supported agents](#supported-agents) · [Documentation](#documentation) ·
[Contributing](#contributing)

## Why

You find a useful skill on GitHub and want it in Claude Code, Cursor and Copilot.

<table>
<tr><th>Without agentry</th><th>With agentry</th></tr>
<tr><td>

```bash
git clone https://github.com/some/skill /tmp/s
cp -r /tmp/s/skills/reviewer .claude/skills/
cp -r /tmp/s/skills/reviewer .cursor/rules/
# paste its MCP config into .mcp.json by hand
# which commit was it? nobody knows
```

</td><td>

```bash
agentry add some-skill     # pin + install everywhere
agentry update             # pull upstream fixes
agentry remove some-skill  # nothing left behind
```

</td></tr>
</table>

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#5A4FCF','primaryTextColor':'#F8FAFC','lineColor':'#22D3EE','primaryBorderColor':'#22D3EE','secondaryColor':'#1E1E2E'}}}%%
flowchart LR
  Y["<b>.agentry.yml</b><br/>declare once"] --> S{{"agentry sync"}}
  S --> C["Claude Code<br/><code>.claude/</code>"]
  S --> U["Cursor<br/><code>.cursor/</code>"]
  S --> G["Gemini CLI<br/><code>.gemini/</code>"]
  S --> O["OpenCode<br/><code>.opencode/</code>"]
  S --> X["Codex · Windsurf · Kimi · Copilot · Kiro"]
  S -.->|"target_profiles — no code"| N["your own agent"]
```

- **Edit once, every agent sees it.** Installs are symlinks into one shared store.
- **Reproducible.** `.agentry.lock` pins exact commits; `agentry sync --frozen` gives CI and
  teammates the same setup.
- **Never touches what you wrote.** Config merges write only agentry's own entries, and
  `remove` reverses every install. These are [CI-enforced guarantees](tests/test_guarantees.py).
- **Any agent, even your own.** Nine are built in; add another in a few lines of config.

agentry is not an agent or a runtime: it installs files, then gets out of the way. More in
[How it works](docs/how-it-works.md).

## Install

The script installers require [Cosign](https://docs.sigstore.dev/cosign/system_config/installation/)
on your PATH to verify the signed release checksums.

```bash
# macOS / Linux
curl -fsSL https://raw.githubusercontent.com/OpenTechIL/agentry/main/install.sh | sh

# Homebrew
brew install OpenTechIL/tap/agentry
```

```powershell
# Windows (PowerShell)
irm https://raw.githubusercontent.com/OpenTechIL/agentry/main/install.ps1 | iex
```

Check it with `agentry --version`. No Python needed. Native installers (`.pkg`, `.exe`, `.deb`,
`.rpm`), `uv`/`pipx`, devcontainers, updating, and the `agy` alias clash are in
**[docs/install.md](docs/install.md)**.

## Quickstart

Run these in your project's root folder:

```bash
agentry init --target claude      # creates .agentry.yml, adds the default catalog
agentry search                    # what can I install?
agentry add markitdown-for-ai     # download + install, pinned to a commit
agentry status                    # what's installed, and where
agentry doctor                    # health check
```

Then commit `.agentry.yml` and `.agentry.lock`. A teammate or CI reproduces your setup with:

```bash
agentry sync --frozen
```

The **[full quickstart](docs/quickstart.md)** shows the real output of every step and what each
one did.

## Skills

agentry ships two skills of its own. Install them and you can drive agentry by talking to your
agent:

```bash
agentry add use-agentry
agentry add create-playbook-agentry
```

| Skill | Then ask your agent |
|---|---|
| **`use-agentry`** | *"add skill `https://github.com/OpenTechIL/markitdown-for-ai`"*: it installs the skill through agentry, so it's tracked and pinned. Paste `npx skills add …` and it offers the agentry way instead. |
| **`create-playbook-agentry`** | *"create a playbook that bootstraps this project"*: it writes a [playbook](docs/playbooks.md), validates it with a dry run, and runs it only when you say so. Say *"dry run"* and it only shows the plan. |

To install any other skill:

| The skill is… | Command |
|---|---|
| in a catalog | `agentry add <name>` |
| a repo with `skills/<name>/` | `agentry source add <src> <git-url>`, then `agentry list` and `agentry add <src>/skill/<name>` |
| a repo whose root is the skill | `agentry source add <src> <git-url>`, then `agentry add <src>/skill/<name> --path .` |
| self-installing (runs its own CLI) | `agentry add … --generate-command "…" --produces "…"`, then `agentry sync --allow-run` |

The default catalog lists `arckit`, `caveman`, `claude-skills`, `superpowers`, `ui-ux-pro-max`,
`graphify`, `markitdown-for-ai`, `ponytail`, `use-agentry` and `create-playbook-agentry`.
Browse it with `agentry search`.

More, including how to get your repo into the catalog: **[docs/skills.md](docs/skills.md)**.

## Playbooks

A playbook is a YAML file that sets up a project in steps: shell commands, agentry commands,
and prompts that agentry sends to an agent CLI running headless.

```bash
agentry playbook claude setup.playbook.yml --dry-run   # show the plan, run nothing
agentry playbook claude setup.playbook.yml             # show the plan, ask, then run
```

Each step must exit 0 for the next one to run. Guide: **[docs/playbooks.md](docs/playbooks.md)**.
Build one visually in the browser with the **[playbook builder](https://opentechil.github.io/agentry/playbook-builder/)**
(a single offline-capable HTML file: [`docs/playbook-builder/index.html`](docs/playbook-builder/index.html)).
Format reference: the versioned **[playbook spec](docs/spec/playbook/index.md)** (v1.0.0).

## Commands

| Command | What it does |
|---|---|
| `agentry init [-t TARGET]...` | Set up a project, or add targets to one. |
| `agentry search [QUERY]` | Browse the catalogs. |
| `agentry add <ref>` | Install a component or a whole catalog repo. |
| `agentry remove <ref>` | Uninstall and drop it from the config. |
| `agentry list` | Everything your sources provide. |
| `agentry sync [--frozen]` | Make the disk match the config and lock. Safe to re-run. |
| `agentry update [SOURCES]...` | Pull upstream changes and re-pin. |
| `agentry status` / `why <ref>` | What's installed, where, and where it came from. |
| `agentry doctor [--strict]` | Find problems, with the fix for each. |
| `agentry playbook [ENGINE] <file>` | Run a playbook. |

Every command and flag: **[docs/commands.md](docs/commands.md)**.

## Supported agents

| Component | Claude Code | Cursor | Gemini CLI | OpenCode | Codex | Windsurf | Kimi | Copilot | Kiro |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| skill | ✓ | — | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| agent | ✓ | ✓ | ✓ | ✓ | — | — | — | ✓ | — |
| command | ✓ | ✓ | ✓ | ✓ | — | ✓ | — | ✓ | — |
| tool | ✓ | — | — | ✓ | — | — | — | — | — |
| hook | ✓ | — | ✓ | — | — | ✓ | — | — | — |
| mcp | ✓ | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ |

Plus a tool-neutral `agents` target (`.agents/skills/`). Another agent can be added in
`.agentry.yml` without code: see [How it works](docs/how-it-works.md#adding-a-tool-agentry-has-never-heard-of).

## Documentation

Website: **<https://opentechil.github.io/agentry/>**

| I want to… | Read |
|---|---|
| install or update agentry | [Install](docs/install.md) |
| try it step by step | [Quickstart](docs/quickstart.md) |
| understand sources, targets, catalogs, drivers | [How it works](docs/how-it-works.md) |
| install skills, or use agentry's own skills | [Skills](docs/skills.md) |
| script a project setup | [Playbooks](docs/playbooks.md) · [Playbook builder](https://opentechil.github.io/agentry/playbook-builder/) · [Playbook spec](docs/spec/playbook/index.md) |
| look up a command or flag | [Commands](docs/commands.md) |
| look up a `.agentry.yml` key | [Configuration](docs/config-reference.md) |
| publish my own skills or a catalog | [Authoring](docs/authoring.md) |
| fix an error | [Troubleshooting](docs/troubleshooting.md) · [FAQ](docs/faq.md) |
| understand the internals | [Architecture](docs/architecture.md) · [Knowledge base](docs/knowledge-base.md) |
| see what changed | [Changelog](CHANGELOG.md) |

## Contributing

Contributions are welcome: new targets, component types, catalog entries, docs and fixes.

```bash
git clone https://github.com/OpenTechIL/agentry && cd agentry
uv venv && uv pip install -e ".[dev]"
uv run pytest
```

Keeping `agentry sync` idempotent and the safety guarantees intact is the one hard rule. Read
[CONTRIBUTING.md](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md) first.
[Branding kit](docs/branding-kit.md) for the name and tone.

## License

[MIT](LICENSE) © 2026 OpenTech.
