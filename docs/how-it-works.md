# How it works

## Concepts in 60 seconds

Five nouns. Once these click, the whole CLI reads naturally.

| Term | In plain words | Example |
|---|---|---|
| **Component** | One thing you install. Six kinds: `skill`, `agent`, `command`, `tool`, `hook`, `mcp`. | a code-review skill |
| **Source** | Where components come from — a git repo, or a folder on your machine. | `github.com/obra/superpowers` |
| **Target** | An AI tool you want to install *into*. | `claude`, `cursor`, `gemini` |
| **Catalog** | A published index mapping a short name to a source, so you can install by name instead of by URL. | `agentry add caveman` |
| **Driver** | The rules for where each component type goes *for one target*. Nine ship built in; you can define your own in config. | skills → `.claude/skills/<name>/` |

And three files, which behave just like their equivalents in other package managers:

| File | Commit it? | Analogous to | What it is |
|---|---|---|---|
| `.agentry.yml` | **yes** | `package.json` | What you *want*. Hand-editable; your comments survive agentry's own edits. |
| `.agentry.lock` | **yes** | `package-lock.json` | Exact resolved commits, so installs are reproducible. |
| `.agentry/` | no (git-ignored) | `node_modules/` | The local store of downloaded sources. |

A component's full name is `<source>/<type>/<name>` — for example
`superpowers/skill/writing-plans`. That's what commands like `add`, `remove` and `why`
take. You rarely have to type one out: `agentry list` prints the real names, and installing
by catalog name (`agentry add superpowers`) grabs everything a repo offers at once.

## What makes it different

agentry optimizes the thing you do most — *editing* agent context — and refuses to do the
things that quietly break a project. No compile step, no generated artifact to regenerate,
no silent overwrites.

- **Edit once, every agent sees it instantly.** The default install is a live **symlink**
  into one shared store, so changing a skill in one place updates Claude, Cursor, Copilot
  and the rest immediately. There's no rebuild or re-sync step in your editing loop.
- **Works with any agent — even one you invented.** The list of supported tools isn't
  closed. You can add a brand-new or in-house agent in a few lines of config (no fork, no
  plugin, no waiting for a release), and `agentry target add` can fetch someone else's
  definition so you don't have to write even that.
- **It never touches what you wrote.** Merging into a config file writes only the keys it
  owns; a symlink refuses to overwrite a real file; `agentry remove` reverses cleanly.
  These are [CI-enforced guarantees](https://github.com/OpenTechIL/agentry/blob/main/tests/test_guarantees.py), not promises.
- **Loud, never silent.** `agentry doctor` surfaces problems — undefined targets, unset
  environment variables, on-disk drift — *before* they bite you mid-session.
- **Reproducible.** A committed lockfile pins exact commits, and `agentry sync --frozen`
  installs strictly from it, so CI and your teammates get identical setups.
- **Portable.** Emit a standard `AGENTS.md`, import other agent-package formats, and
  translate a component's content when a tool needs a different shape.

### Isn't `AGENTS.md` enough?

For a single repo you maintain by hand, often yes — and agentry is **not a competing
standard**. It's the dependency layer *above* the standard: you still keep `AGENTS.md`
(agentry can generate one with `agentry emit agents-md`). What agentry adds is what a flat
file can't do: **pinning** sources to exact commits, **transitive resolution** of what a
skill itself depends on, **fanout** into every tool's native layout at once, and
**reversible installs** that never clobber your edits. The moment you share components
across repos or teammates, a hand-copied `AGENTS.md` becomes the copy-paste problem agentry
exists to retire.

## How install works

Each component type has a natural home in each tool. For Claude Code:

| Component type | How it installs | Where it lands |
|---|---|---|
| `skill` | symlink | `.claude/skills/<name>/` |
| `agent` | symlink | `.claude/agents/<name>.md` |
| `command` | symlink | `.claude/commands/<name>.md` |
| `tool` | symlink | `.claude/tools/<name>/` |
| `hook` | config merge | `.claude/settings.json` → `hooks` |
| `mcp` | config merge | `.mcp.json` → `mcpServers` |

There are two install styles, because the two kinds of thing need different handling:

- **Symlink**, for files and directories. A pointer into the shared `.agentry/` store, so
  an edit is instantly visible to every tool. agentry refuses to replace a real file, or a
  symlink it doesn't own.
- **Config merge**, for hooks and MCP servers, which have to live *inside* a shared JSON or
  TOML file. agentry writes only the entries it owns (a named entry such as an MCP server, or
  its own hook groups inside an event) and leaves everything else exactly as it found it: your
  entries, your key order, and TOML comments. JSON with comments (JSONC) isn't supported, so
  agentry leaves such a file untouched and warns instead of merging into it.

Prefer committable real files over symlinks? Override the rule for that component type.
Note that the install style is a property of *where a type goes for a target*, not of an
individual component:

```yaml
target_profiles:
  claude:
    skill:
      strategy: copy
      dest: .claude/skills/{name}
```

Not every tool supports every type — Cursor, for instance, has nowhere to put skills, tools
or hooks (see the [support matrix](#supported-agents)). Unsupported combinations are
skipped with a warning rather than failing your sync.

### Memory files

Beyond the six component types, each target has a **memory file**: the always-loaded
instruction file the tool reads every session (`.claude/CLAUDE.md`, `AGENTS.md`,
`GEMINI.md`, `.github/copilot-instructions.md`, …).

`agentry emit triggers` writes a small, marker-delimited block there listing each skill and
*when to use it*. That matters because some harnesses don't automatically notice installed
skills — this is how they learn a skill exists. Like a config merge, it only ever touches
its own block.

### Adding a tool agentry has never heard of

Both sides of the mapping are data, not code. A source repo can describe its own layout
(`agentry.yaml`), components can declare dependencies that agentry resolves recursively,
and you can define a **brand-new agent** entirely in `.agentry.yml` under
`target_profiles` — no fork, no plugin, no pull request.

That definition is shareable: publish it in a catalog and anyone can run
`agentry target add <name>` to support the tool without writing any config themselves.
Defining a target and activating it are separate steps: `target add` (or hand-written
`target_profiles`) makes a name *resolvable*; `agentry target use <name>` is what actually
turns it on for the current project — the same command you'd use for a built-in like
`codex` or `opencode`, which need no overlay at all. See `agentry target drivers` for the
full built-in list.

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#5A4FCF','primaryTextColor':'#F8FAFC','lineColor':'#22D3EE','primaryBorderColor':'#22D3EE','secondaryColor':'#1E1E2E'}}}%%
flowchart LR
  B["built-in drivers<br/>claude · cursor · gemini · …"] --> M["resolved<br/>capability map"]
  P["<b>target_profiles</b><br/>(your .agentry.yml)"] -.->|"deep-merge — adds or overrides"| M
  M --> I["agentry sync<br/>installs to each agent"]
```

Full details: the [configuration reference](config-reference.md) for every key, and
[architecture](architecture.md) for the design.

## Safe by construction

agentry never clobbers what you wrote, and every install fully reverses. These aren't
promises — they're [CI-enforced guarantees](https://github.com/OpenTechIL/agentry/blob/main/tests/test_guarantees.py):

- **It never overwrites hand-edited config.** A config merge writes only the entries it owns
  and leaves the rest of your `.mcp.json` / `settings.json` (key order and your own entries)
  untouched. A file it can't parse, such as JSON with comments, is left alone with a warning.
  A symlink install refuses to clobber a path it doesn't own.
- **`agentry remove` truly reverses.** It deletes exactly its own symlinks and merged keys,
  then prunes the directories that are now empty. No stale files, no empty shells.
- **One resolution path.** `agentry status` runs the same resolver as `agentry sync`, so it
  can't report drift that install didn't actually produce.
- **A stable lockfile.** Re-running `agentry sync` with unchanged inputs rewrites
  `.agentry.lock` byte-for-byte — no mystery churn in your diffs.
- **Untrusted input stays in its lane.** Destinations published by a catalog are validated
  and confined to your project, so a catalog can't write outside it. Running third-party
  code always requires your explicit consent.

Inspect any component's provenance with **`agentry why <ref>`** — where it came from and
exactly which targets it installs to. No silent autodetection.

## Supported agents

Nine agents ship as built-in drivers. A `—` means the agent has no such concept (or uses a
format agentry can't write yet). You can add more, or override any path, from
`.agentry.yml` alone.

| Component | Claude Code | Cursor | Gemini CLI | OpenCode | Codex | Windsurf | Kimi | Copilot | Kiro |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| skill | ✓ | — | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| agent | ✓ | ✓ | ✓ | ✓ | — | — | — | ✓ | — |
| command | ✓ | ✓ | ✓ | ✓ | — | ✓ | — | ✓ | — |
| tool | ✓ | — | — | ✓ | — | — | — | — | — |
| hook | ✓ | — | ✓ | — | — | ✓ | — | — | — |
| mcp | ✓ | ✓ | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ |

Plus a tool-neutral **`agents`** target that installs skills to `.agents/skills/` (the open
Agent-Skills layout), so they're portable to any `AGENTS.md`-aware tool. Exact destination
paths per agent are in [docs/architecture.md](architecture.md#built-in-drivers).
