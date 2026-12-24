# Playbooks

A **playbook** is a file that sets up a project in steps. A step is a shell command, an
agentry command, or a **prompt** that agentry sends to an agent CLI (Claude Code, …)
running headless. Steps run in order, and each one must exit with code 0 before the next
one starts.

```bash
agentry playbook claude setup.yml           # run with Claude Code as the engine
agentry playbook setup.yml                  # engine = the project's only active target
agentry playbook setup.yml --dry-run        # show the plan, run nothing
agentry playbook claude setup.yml --var BUNDLE_DIR=kb --yes   # CI: no questions
```

The format is defined by the versioned [playbook spec](spec/playbook/index.md) (current:
[v1.1.0](spec/playbook/v1.1.0.md), file format `playbook: 1`). This page is the guide; the spec
is the reference. The dry-run plan shows which spec version agentry checked the file against.

To build one visually, open the **[playbook builder](playbook-builder/index.html)**: load a YAML file
(upload, drag and drop, or paste), edit it as a flow of steps (click a step to edit it, **+** on a
connector inserts one, drag to reorder; prompts get a Markdown editor with a visual mode and RTL/LTR), and download it as `<name>.v<version>-<YYMMDD>.yml`. It runs entirely in
your browser, and you can also save the single HTML file and open it offline.

To start from a working example, click **Playbook catalog** in the builder. The builder loads
the catalog when the page opens; the dialog searches the `playbooks` section of agentry's catalog (`registry/repositories.json`) by name, description
or tag, and opens the one you pick. Link straight to an example with
`playbook-builder/index.html?example=<name>`. Use another catalog with `?catalog=<url>`, or
open a catalog JSON file from **Catalog source** in the dialog. The twenty examples
(TDD, explore-plan-code-commit, bug fix, code review, spec-driven feature, security audit,
dependency upgrade, release notes and more) are in
[`examples/playbooks/`](https://github.com/OpenTechIL/agentry/tree/main/examples/playbooks).

To have your agent write playbooks for you, install the `create-playbook-agentry` skill
(`agentry add create-playbook-agentry`). It writes the file, validates it with `--dry-run`,
and runs it only when you ask. Tell it "dry run" and it stops after showing the plan.

!!! warning "A playbook runs code"
    Steps run shell commands, and prompt steps let an agent edit files. agentry prints the
    whole plan (every command and prompt, with variables filled in) and asks before it runs
    anything. Only run playbooks you have read.

## A complete example

```yaml
playbook: 1                      # format version (required)
requires:
  agentry: ">=0.4,<1"            # refuse to run on other agentry versions
  engines: [claude]              # engines it was tested with (others get a warning)

meta:
  name: israel-tender-kb         # required
  version: 1.0.0
  description: LLM-Wiki knowledge base for tender work
  authors: ["OpenTech IL"]
  license: Apache-2.0
  copyright: "© 2026 OpenTech IL"
  homepage: https://github.com/OpenTechIL/playbooks
  origin:
    - https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f

vars:
  BUNDLE_DIR:
    description: Folder for the knowledge bundle
    default: kb
  CLIENT:
    description: Client name
    pattern: "^[A-Za-z ]+$"

defaults:
  timeout: 20m

steps:
  - id: git-init
    run: git init .

  - id: agentry-init
    agentry: [init, --target, "{{ENGINE}}"]

  - id: use-agentry
    agentry: [add, use-agentry]

  - id: kb
    name: Build the knowledge base
    prompt: |
      Create an LLM Wiki (Karpathy's concept) with OKF knowledge.
      bundle folder: `{{BUNDLE_DIR}}`
      inbox folder: `INBOX`, raw folder: `raw`.
      The ingest command copies from `INBOX` into `raw`.
      Deliverables are for {{CLIENT}}.
```

The file is YAML. JSON works too, since every JSON file is valid YAML. Unknown keys are
errors, so a typo like `promt:` fails when the file loads instead of being ignored.

## Steps

Each step has an `id` (unique) and **exactly one** of these:

| Key | Runs |
|---|---|
| `run: "text"` | A shell command. macOS/Linux: `sh -e -c`. Windows: a temporary `.bat` file through `cmd.exe`. |
| `run: [argv, …]` | A program with arguments, without a shell. It behaves the same on every OS, so prefer it. |
| `agentry: [args, …]` | An agentry command, run inside the current agentry (same version, no PATH lookup). |
| `prompt: \|` | Text sent to the engine on **stdin**. |
| `include: path-or-url` | The steps of another playbook. See [Reusing playbooks](#reusing-playbooks). |

Optional fields: `name`, `cwd` (relative to the project), `env` (a map), `timeout`
(`90`, `30s`, `15m`, `1h`), `continue_on_error` (default `false`). `defaults:` sets
`timeout` and `cwd` for every step.

**Success is the exit code.** A step succeeds if and only if it exits 0. That includes
prompt steps: the engine CLI's exit code decides, and agentry does not ask an LLM whether
the work was done. To check a result, add a `run` step after the prompt.

**Multi-line `run:`** runs line by line and stops at the first line that fails. On
macOS/Linux that is `sh -e`. On Windows agentry adds
`if errorlevel 1 exit /b %errorlevel%` after each top-level line (not inside `( … )`
blocks, and not after a line that continues with `^`). A plain `.bat` file would keep going.

A timed-out step reports exit code 124.

## Reusing playbooks

Needs agentry 0.5.0 or newer. Both keys take a file path or an `http(s)` URL.

**`meta.extend`** builds on another playbook. Its steps run first and yours are appended.
Anything else you set (`requires`, `vars`, `defaults`, the rest of `meta`) overrides its value:

```yaml
playbook: 1
meta:
  name: billing-service
  extend: ../shared/python-service.playbook.yml
vars:
  OWNER: {default: billing}      # changes the default, keeps the base's description and pattern
steps:                           # optional: leave out to only override
  - id: commit
    run: [git, add, -A]
```

A step is never replaced. If both files use the same step id, the playbook doesn't load.

**`include`** runs another playbook's steps at that point:

```yaml
steps:
  - id: setup
    include: setup.playbook.yml                       # its step `init` becomes `setup.init`
  - id: ci
    include: https://example.com/playbooks/ci.playbook.yml
```

The included playbook's variables are added to yours, and yours win when both declare the same
one. Its `defaults` apply only to its own steps. `cwd`, `env`, `timeout` and
`continue_on_error` can't be set on an include step.

- A relative path starts from the file that contains it. Neither key can use `{{NAME}}`.
- Extended and included playbooks can extend and include others. Loops are refused.
- You can paste a GitHub, GitLab or Bitbucket file page URL. agentry reads the raw file.
- A playbook from a URL can't load files from your machine, only other URLs.

!!! warning "A URL can change"
    agentry fetches URLs on every run, a dry run included, and doesn't pin them. The plan shows
    each one's sha256 and every step it adds. With `--yes` nobody reads that plan, so in CI
    prefer files in your repository or URLs that contain a commit id.

## Variables

Write `{{NAME}}` anywhere in `run`, `agentry`, `prompt`, `cwd` or `env`. `\{{` produces a
literal `{{`. Before anything runs, agentry checks that every reference names a declared
or built-in variable.

Declared under `vars:`, each with optional `description`, `default`, `pattern` (a regex
the whole value must match) and `secret: true` (hidden when typed, `****` in the plan).

A variable's value comes from the first source that has one:

1. `--var NAME=value`
2. `--vars-file vars.yml` (a `NAME: value` map)
3. the environment variable `AGENTRY_VAR_NAME`
4. `default:`
5. a question in the terminal
6. otherwise an error, before any step runs (`--no-input`, CI, or no terminal)

Built-in variables (they cannot be declared or set): `ENGINE`, `PROJECT_DIR`,
`PROJECT_NAME`, `DATE` (YYYY-MM-DD), `YY_MM_DD`, `OS` (`windows` or `posix`).

## The engine

The engine is the agent CLI that runs prompt steps, named like a target (`claude`, …):

| You run | Engine |
|---|---|
| `agentry playbook <engine> <file>` | The one you named |
| `agentry playbook <file>` in a project with **one** active target | That target |
| `agentry playbook <file>` in a project with **several** active targets | Error: name one |
| `agentry playbook <file>` with no `.agentry.yml` | Error: name one |

The engine's name is in `{{ENGINE}}` even when no step is a prompt.

How agentry invokes an engine is data. The built-in `claude` entry is
`claude -p --permission-mode acceptEdits`, which lets the agent edit files but not run
arbitrary shell commands. Override it, or add other engines, in `.agentry.yml`:

```yaml
engine_profiles:
  claude:
    command: [claude, -p, --permission-mode, acceptEdits, --model, opus]
  codex:
    command: [codex, exec, "-"]
```

The prompt always goes to the command's stdin, so prompts in any language and with any
characters reach it unchanged. If a playbook has prompt steps and the engine's command is
not on PATH, the run stops before the first step.

## Running safely

- The plan shows the file's sha256, its license and origin, the engine command, every
  variable (with where its value came from), and every step with variables filled in.
- Without `--yes` agentry asks `Run N step(s)?`. With no terminal (CI) and no `--yes`,
  it refuses and runs nothing.
- `--dry-run` prints the plan and exits 0. Missing variables show as `<unset: NAME>`.
- An `agentry` step cannot start `agentry playbook`. Use `include` to run another playbook.
- A playbook changes `.agentry.yml` or `.agentry.lock` only through the agentry commands
  its steps run. agentry does not record that a playbook ran.

## Not yet available

Planned: running a playbook straight from a URL (`agentry playbook <url>`), pinning URLs by
sha256, `prompt_file:`, continuing an engine
session across prompts, resume after a failure, and running playbooks listed in catalogs
(`agentry playbook` with no argument, and `search`). Today a catalog's `playbooks` section is
read only by the playbook builder; the file you pass to the CLI must be local.
