# Skills

A **skill** is a folder with a `SKILL.md` that tells an AI agent how to do one kind of task.
agentry installs skills (and agents, commands, tools, hooks and MCP servers) from git repos
into every AI tool your project targets, pins them in `.agentry.lock`, and removes them
cleanly.

This page covers:

- [agentry's own skills](#agentrys-own-skills): two skills that teach your agent to use agentry;
- [installing third-party skills](#installing-third-party-skills), in four ways;
- [getting a repo into the catalog](#getting-a-repo-into-the-catalog), so others can install it by name.

## agentry's own skills

This repo ships two skills, both in the default catalog. Install them and your AI agent can run
agentry for you: you ask in plain words, and it runs the commands.

| Skill | Install | What your agent can then do |
|---|---|---|
| [`use-agentry`](https://github.com/OpenTechIL/agentry/blob/main/skills/use-agentry/SKILL.md) | `agentry add use-agentry` | Install skills through agentry, so they're tracked in `.agentry.yml` / `.agentry.lock`. Suggest a repo for the public catalog. |
| [`create-playbook-agentry`](https://github.com/OpenTechIL/agentry/blob/main/skills/create-playbook-agentry/SKILL.md) | `agentry add create-playbook-agentry` | Write a [playbook](playbooks.md) (a step-by-step setup script), check it with a dry run, and run it when you say so. |

Install both at once:

```bash
agentry add use-agentry
agentry add create-playbook-agentry
```

They land in each target's skills folder (for Claude Code, `.claude/skills/<name>/`), and your
agent picks them up in its next session.

### `use-agentry`: install skills by asking

Things you can say to your agent:

| You say | The agent |
|---|---|
| *"add skill `https://github.com/OpenTechIL/markitdown-for-ai`"* | Runs `agentry source add …`, `agentry list`, `agentry add …`, `agentry sync`, and tells you where the skill landed. |
| *"install skill `owner/repo`"* | The same, from the short form. |
| Pastes `npx skills add owner/repo` | Offers two options: the agentry equivalent (tracked), or your command as-is. |
| *"add `owner/repo` to the agentry registry"* | Files an issue or opens a catalog PR with `gh`, or gives you a prefilled issue link. See [below](#getting-a-repo-into-the-catalog). |

After it installs a skill from a public repo that the catalog doesn't list yet, it offers once
to suggest that repo for the catalog.

### `create-playbook-agentry`: write setup scripts by asking

A [playbook](playbooks.md) is a YAML file of steps: shell commands, agentry commands, and
prompts that agentry sends to an agent running headless. The skill writes playbooks that follow
the versioned [playbook spec](spec/playbook/index.md) (currently
[v1.1.0](spec/playbook/v1.1.0.md)).

| You say | The agent |
|---|---|
| *"create a playbook that bootstraps this project"* | Asks what it needs, writes `<name>.playbook.yml`, runs `agentry playbook claude <file> --dry-run` until the file is valid, shows you the plan, and asks whether to run it. |
| *"dry run it"* / *"just show me, don't run anything"* | Writes and validates the file, shows the plan, and **stops**. No step runs. |
| *"run it"* (after you've seen the plan) | Runs `agentry playbook claude <file>`. agentry shows the plan again and asks you to confirm. |
| *"add a step that installs superpowers"* | Edits the file, bumps `meta.version`, and dry-runs it again. |

It starts from a [template](https://github.com/OpenTechIL/agentry/blob/main/skills/create-playbook-agentry/template.playbook.yml) you can
also copy by hand.

## Installing third-party skills

Most skills on GitHub don't follow agentry's `skills/<name>/` layout. Four ways to install
them anyway, easiest first.

### 1. By name, from a catalog

The path of least resistance, and what `agentry init` sets you up for:

```bash
agentry add arckit                   # everything the repo provides
agentry add arckit --type skill      # only its skills (flag is repeatable)
agentry add arckit@code-review,lint  # only the components you name
```

The **default catalog** is this repo's
[`registry/repositories.json`](https://github.com/OpenTechIL/agentry/blob/main/registry/repositories.json), registered under the name
`agentry` on `init`. It currently carries ten curated repos: `arckit` (enterprise
architecture governance), `claude-skills` (66 language/framework/infra expert skills),
`superpowers` (process skills for TDD, debugging and planning), `ui-ux-pro-max`,
`graphify`, `markitdown-for-ai`, `use-agentry`, `create-playbook-agentry` (writes and
dry-runs [playbooks](playbooks.md)), `ponytail` (steers agents toward minimal
code) and `caveman` (compresses agent output while keeping accuracy).

Add your own catalog alongside it, or drop the default entirely:

```bash
agentry catalog add team https://catalog.example.com/repositories.json
agentry catalog remove agentry
```

### 2. Straight from a repo (`--path`)

When the repo *is* the skill (its root holds `SKILL.md`), or keeps it somewhere unusual:

```bash
agentry source add cool https://github.com/some/cool-skill
agentry add cool/skill/cool-skill --path .          # or --path packages/my-skill
```

### 3. Repos using the `.apm/` layout

An `.apm/` package tree works as a source as-is — agentry finds its skills, agents and
prompts and installs them under its own naming, with no republishing needed:

```bash
agentry source add some-pkg https://github.com/org/some-pkg
agentry list                          # see what it provides
agentry add some-pkg/skill/<name>
```

(`agentry import apm` converts a matching `apm.yml` manifest into `.agentry.yml`.)

### 4. Skills that install themselves (`generate`)

Some tools ship no skill file and instead generate one by running their own CLI. Declare
the commands and the files they produce. **Running them is opt-in** — agentry will not
execute third-party code without `--allow-run` or an explicit `agentry trust`:

```bash
agentry add graphify/skill/graphify \
  --generate-setup "uv tool install graphifyy" \
  --generate-command "graphify install --project" \
  --produces ".claude/skills/graphify"
agentry sync --allow-run
```

`--produces` is the contract that keeps uninstall safe: `agentry remove` deletes exactly
those paths and nothing else.

## Getting a repo into the catalog

Want a repo added to [`registry/repositories.json`](https://github.com/OpenTechIL/agentry/blob/main/registry/repositories.json) so others
can install it by name? Two ways, both fine:

- **Open a PR.** Clone this repo, run
  `agentry catalog add-repo <git-url> [--summary "…"] [--discover]`, commit, and open a
  pull request. A `…/tree/<ref>/<subdir>` URL infers the ref and subdir for you, and
  `--discover` pre-fills the component list by actually cloning and scanning the repo. See
  the [PR template](https://github.com/OpenTechIL/agentry/blob/main/.github/PULL_REQUEST_TEMPLATE.md).
- **Just ask.** [File an issue](https://github.com/OpenTechIL/agentry/issues) with the repo
  URL and a one-line summary, and a maintainer will add it.

[docs/authoring.md](authoring.md) covers what makes a good entry and what reviewers
look for. With the [`use-agentry`](https://github.com/OpenTechIL/agentry/blob/main/skills/use-agentry/SKILL.md) skill installed, either
route is one sentence to your agent: *"add `https://github.com/owner/repo` to the agentry
registry"*. It uses `gh` when it's installed and logged in, and otherwise gives you a prefilled
issue link. After you install a skill from a public repo that isn't in the catalog yet, the
skill also offers, once, to suggest it.
