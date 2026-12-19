# Quickstart

No agentry yet? [Install it](install.md) first.

A real walkthrough, about five minutes. Every command below was actually run, and the
output is what it printed (the wider tables are trimmed to fit this page). Follow along in
a scratch directory and you'll see the same thing.

## 1. Set up a project

Run this in a git repo. agentry reads its config from the directory you're in, so use your
project root:

```console
$ agentry init --target claude
Initialized agentry for targets: claude
  catalog 'agentry' → https://raw.githubusercontent.com/OpenTechIL/agentry/refs/heads/main/registry/repositories.json
  added .agentry/ to .gitignore
```

Three things just happened:

1. **`.agentry.yml` was created** — your declaration file, currently listing `claude` as
   the only target. Add more up front with repeated `-t` flags:
   `agentry init -t claude -t cursor -t copilot`. Adding a target to a project you already
   initialized works the same way — re-run `agentry init -t codex` (it adds `codex` and
   syncs instead of erroring), or use `agentry target use codex` directly. See
   `agentry target drivers` for the full list of built-in targets.
2. **A catalog was registered**, so you can install things by short name right away with no
   URLs to look up. (Skip it with `--no-default-catalog`.)
3. **`.agentry/` was added to `.gitignore`** — that's the download cache, like
   `node_modules/`. It should never be committed.

## 2. See what's available

```console
$ agentry search
                                  Catalog repositories
┏━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ repo              ┃ catalog ┃ components ┃ summary                                   ┃
┡━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ arckit            │ agentry │ whole repo │ ArcKit — enterprise architecture          │
│                   │         │            │ governance toolkit …                      │
│ caveman           │ agentry │ whole repo │ Caveman — compresses agent output by ~65% │
│ claude-skills     │ agentry │ whole repo │ Fullstack dev skill pack — 66 language,   │
│                   │         │            │ framework and infra expert skills …       │
│ markitdown-for-ai │ agentry │ 1 curated  │ MarkItDown4AI — converts documents to     │
│                   │         │            │ Markdown for AI agents.                   │
│ superpowers       │ agentry │ whole repo │ Superpowers — a library of process skills │
└───────────────────┴─────────┴────────────┴───────────────────────────────────────────┘
```

`agentry search <query>` filters the list. **"whole repo"** means agentry installs
everything the repo provides; **"1 curated"** means the catalog author picked out specific
components.

## 3. Install something

```console
$ agentry add markitdown-for-ai
Added markitdown-for-ai (1 component(s) from catalog)
  resolved markitdown-for-ai → 60d03a0cdb6e
  + link .claude/skills/document-to-markdown
```

Read that bottom-up: agentry resolved the repo to commit `60d03a0cdb6e` (recorded in
`.agentry.lock`), then created one **link** at `.claude/skills/document-to-markdown`.
Claude Code picks the skill up on its next session.

`add` does the download *and* the install, so there's no separate step to remember. It also
writes the component into `.agentry.yml`, which is what makes your setup reproducible.

## 4. Look at what it did

```console
$ ls -l .claude/skills/
document-to-markdown -> ../../.agentry/markitdown-for-ai/skills/document-to-markdown
```

It's a **symlink** into the store, not a copy. That's the default because editing the skill
in one place then instantly updates every tool that uses it — no re-sync. (If you'd rather
commit real files, see [the FAQ](faq.md#what-gets-committed-to-git-symlinks-or-files).)

Two commands answer "what's installed, and where did it come from?":

```console
$ agentry status
┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━┓
┃ ref                          ┃ target ┃ where                        ┃ state ┃
┡━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━┩
│ markitdown-for-ai/skill/doc… │ claude │ .claude/skills/document-to-… │ ok    │
└──────────────────────────────┴────────┴──────────────────────────────┴───────┘

$ agentry why markitdown-for-ai/skill/document-to-markdown
markitdown-for-ai/skill/document-to-markdown
├── source: markitdown-for-ai git https://github.com/OpenTechIL/markitdown-for-ai
│   @ 60d03a0cdb6e (ref main)
└── installs to
    └── claude  .claude/skills/document-to-markdown  ok
```

`state: ok` means what's on disk matches what your config asks for. Delete that symlink by
hand and it would read `missing` — then `agentry sync` puts it back.

## 5. Check everything's healthy

```console
$ agentry doctor
  ✓ all  all targets resolve, every component installs, no drift
doctor: all checks passed.
```

`doctor` is the command to run when something feels off. It catches targets you named but
never defined, components a source doesn't actually provide, environment variables your
config references but that aren't set, and on-disk drift. Worth running in CI with
`--strict`.

## 6. Undo it

```console
$ agentry remove markitdown-for-ai/skill/document-to-markdown
Removed markitdown-for-ai/skill/document-to-markdown
  resolved markitdown-for-ai → 60d03a0cdb6e
  - link .claude/skills/document-to-markdown
```

The symlink is gone, the now-empty `.claude/skills/` directory was cleaned up, and the
entry was dropped from `.agentry.yml`. Nothing is left behind — that's a
[tested guarantee](how-it-works.md#safe-by-construction), not a hope.

Note `remove` takes the **full component ref**, not the catalog name. To detach a whole
repo at once, use `agentry source remove markitdown-for-ai`.

## 7. Commit it

```bash
git add .agentry.yml .agentry.lock
git commit -m "add document-to-markdown skill"
```

Now a teammate — or CI — reproduces your exact setup with one command:

```bash
agentry sync --frozen
```

`--frozen` installs strictly from the lockfile and fails rather than resolving anything
new, which is exactly what you want in CI.

## Where to go next

- **New words?** [How it works](how-it-works.md) explains components, sources, targets,
  catalogs and drivers.

- **Source isn't in a catalog?** `agentry source add <name> <git-url>`, then `agentry list`
  to see the component names it offers.
- **Want your AI tool to run these commands for you?** See
  [agentry's own skills](skills.md#agentrys-own-skills).
- **Something not working?** [Troubleshooting](troubleshooting.md) covers the common
  failures. If you hit an error running `agentry` from a subdirectory, that's the first
  entry.
