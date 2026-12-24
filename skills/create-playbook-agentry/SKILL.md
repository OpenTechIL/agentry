---
name: create-playbook-agentry
description: Use when the user wants to write, change, check or dry-run an agentry playbook — a step-by-step bootstrap/setup script run by `agentry playbook` (shell commands, agentry commands and headless agent prompts). Triggers include "create a playbook", "make a bootstrap script for this project", "turn these setup steps into a playbook", "script the project setup with agentry", "dry run the playbook", "validate setup.playbook.yml". Writes the file to playbook spec v1.1.0 (`playbook: 1`), validates it with `agentry playbook --dry-run`, and runs it for real only when the user asks. In dry-run mode it writes and validates but never runs a step.
---

# Create an agentry playbook

A **playbook** is a YAML file that sets up a project in ordered steps: shell commands, agentry
commands, and prompts that agentry sends to an agent CLI (the **engine**, e.g. Claude Code)
running headless. `agentry playbook` prints the full plan, asks, then runs each step. A step
must exit 0 for the next one to run.

This skill writes playbooks to **playbook spec v1.1.0** (file format `playbook: 1`):
<https://github.com/OpenTechIL/agentry/blob/main/docs/spec/playbook/v1.1.0.md>

Read that spec when a rule below is unclear. It is the authority; this skill is a summary.
[`template.playbook.yml`](template.playbook.yml) next to this file is a starting point. People who
prefer a form can use the visual builder: <https://opentechil.github.io/agentry/playbook-builder/>.

## Modes

Pick the mode from what the user said. When unsure, use **write**.

| Mode | User says | You do |
|---|---|---|
| **write** (default) | "create a playbook for …", "script this setup" | Draft → save → dry run → show the plan → offer to run it. |
| **dry run** | "dry run", "just show me", "don't run anything", "validate it" | Draft (or take the existing file) → save → dry run → show the plan. **Stop.** Never run a step. |
| **run** | "run it", "go ahead" — after a dry run they have seen | Real run, with the command below. |
| **edit** | "change the playbook", "add a step" | Edit the file, bump `meta.version`, dry run again. |

A real run executes commands and lets an agent edit files. Never start one unless the user
asked for it in this conversation **after** seeing the dry-run plan.

## Preflight

```bash
agentry --version
```

- Missing: tell the user to install agentry (Homebrew, Scoop, or the repo's `install.sh` /
  `install.ps1`) and stop. You may still write the file, but say it is not validated.
- Older than 0.4.0: `agentry playbook` doesn't exist. Ask them to upgrade.
- A dry run that says `playbook format 1 is not supported` means the agentry is too old or too
  new for this spec. Report it; don't change `playbook:` to get around it.

## Step 1: gather what you need

Find out, asking only for what you can't see in the project or the request:

1. **Goal**: what the project looks like when the playbook is done.
2. **Engine**: the agent CLI for prompt steps. Default `claude`. Only needed if there are
   prompt steps, but always pass one on the command line (see Step 4).
3. **Inputs**: anything that changes per run (names, folders, URLs, tokens). Each becomes a
   variable.
4. **Skills and tools**: which agentry components to install. Check real names with
   `agentry search <word>` or `agentry list`. Never invent a catalog name.
5. **Where to save**: default `<meta.name>.playbook.yml` in the project root, or
   `playbooks/<name>.playbook.yml` if that folder exists.

## Step 2: write the file

Start from `template.playbook.yml`. The shape:

```yaml
playbook: 1                      # spec v1.1.0
requires:
  agentry: ">=0.4,<1"
  engines: [claude]
meta:
  name: my-setup                 # required, kebab-case
  version: 1.0.0
  description: One line on what it sets up
vars:
  BUNDLE_DIR:
    description: Folder for the knowledge bundle
    default: kb
steps:
  - id: git-init
    run: [git, init, .]
  - id: agentry-init
    agentry: [init, --target, "{{ENGINE}}"]
  - id: write-readme
    prompt: |
      Write a README for this project. Keep it under 40 lines.
  - id: check-readme
    run: [test, -f, README.md]
```

### Rules (from the spec)

- **Unknown keys are errors.** Use only keys the spec defines. Top level: `playbook`,
  `requires`, `meta`, `vars`, `defaults`, `steps`. Step: `id`, `name`, `run` | `agentry` |
  `prompt` | `include`, `cwd`, `env`, `timeout`, `continue_on_error`.
- **Exactly one** of `run`, `agentry`, `prompt`, `include` per step. `id`s are unique and match
  `[A-Za-z0-9][A-Za-z0-9_.-]*`.
- **Variables** are `UPPER_SNAKE_CASE`, written `{{NAME}}`. Every reference must be declared or
  built in: `ENGINE`, `PROJECT_DIR`, `PROJECT_NAME`, `DATE`, `YY_MM_DD`, `OS`. Built-ins can't be
  declared. `\{{` is a literal `{{`. No expressions, conditionals or loops.
- **Durations**: `90`, `"30s"`, `"15m"`, `"1h"`.
- An `agentry:` step can't start with `playbook`. To reuse another playbook, by path or URL
  (needs agentry ≥ 0.5.0, so set `requires.agentry: ">=0.5,<1"`):
  - `meta.extend: base.playbook.yml` builds on it: its steps run first, this file's steps are
    appended, and every other key set here overrides it. Shared step ids are an error.
  - `- {id: setup, include: setup.playbook.yml}` runs its steps at that point, with ids like
    `setup.init`. No `cwd`, `env`, `timeout` or `continue_on_error` on that step.
  - Relative paths start from the file that contains them. No `{{NAME}}` in either value.

### Good practice

- **Use the cheapest step that works.** Deterministic work (git, file copies, installs) is a
  `run` or `agentry` step. Use a `prompt` only for work that needs judgment.
- **Check every prompt.** Success is the exit code only, and an engine usually exits 0 even
  when it did half the job. Follow each important prompt with a `run` step that checks the
  result, such as a file existing or a test command passing.
- **Prefer argv lists** (`run: [git, init, .]`) to strings. They run without a shell and
  behave the same on every OS. Use a string only for pipes, `&&` or redirects, and remember
  that strings run with `sh -e` on macOS/Linux but as a `.bat` through `cmd.exe` on Windows.
  `test`, `ls`, `grep` don't exist on Windows. If the playbook is POSIX-only, say so in
  `meta.description`.
- **Make inputs variables**, with a `description`, a sensible `default` when there is one, and
  a `pattern` when the value has a shape. Mark tokens and passwords `secret: true`. Never
  write a secret into the file.
- **Write prompts that stand alone.** The engine starts fresh for every prompt step and does
  not see earlier prompts. Name the files, folders and expected output in each one.
- **Install with agentry steps** (`agentry: [add, <name>]`, then `agentry: [sync]`), not by
  cloning or copying skills by hand, so the project stays reproducible.
- **Credit sources** in `meta.origin` (URLs) and set `meta.license` if the user will share it.
- **Add `timeout`** (in `defaults` or per step) for prompts that could run long.

## Step 3: dry run

Always validate after writing or editing:

```bash
agentry playbook <engine> <file> --dry-run
```

- Name the engine explicitly (e.g. `claude`). Without it, agentry has to infer it from
  `.agentry.yml`, which a new project doesn't have yet.
- To fill variables in the plan, add `--var NAME=value` for each one you know.
- Exit 0 means the file is valid. The plan shows every step with variables filled in;
  variables without a value show as `<unset: NAME>`. That is fine in a dry run.
- Exit non-zero: read the error (it names the key or step), fix the file, dry run again.
  Repeat until it passes. Don't report success before the dry run exits 0.

A dry run runs nothing and changes no files. The engine's program doesn't have to be installed.

## Step 4: report

Tell the user:

1. the file path;
2. the steps in one line each (from the plan);
3. the variables and which ones still need a value;
4. the command to run it for real, filled in:

   ```bash
   agentry playbook claude setup.playbook.yml --var CLIENT="Acme"
   # CI / no questions:
   agentry playbook claude setup.playbook.yml --var CLIENT="Acme" --no-input --yes
   ```

In **dry run** mode, stop here. In **write** mode, ask once whether to run it now.

## Step 5: run (only when asked)

Run the command from Step 4. agentry shows the plan again and asks `Run N step(s)?`, so the
user confirms in their own terminal. Pass `--yes` only when the user said to skip that
question. If a step fails, show its output and step id, fix the cause (the file or the
project), and dry run again before re-running. v1.1.0 has no resume: a re-run starts from
the first step, so steps should be safe to repeat where possible.

## Guardrails

- Never run a playbook the user hasn't seen as a dry-run plan.
- Never change `playbook: 1` or add keys the spec doesn't define. If the spec can't express
  what the user wants (conditionals, loops, resume), say so and
  suggest a `run` step that calls a script in the project.
- Never put secrets, tokens or personal data in the file. Use `secret: true` variables.
- Bump `meta.version` when you change an existing playbook. That is the playbook's version,
  not the spec version.
- Show agentry's errors to the user as they are; don't work around a failed dry run by
  running the steps by hand.
