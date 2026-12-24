# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

## [0.5.0] — 2026-12-24

### Added

- Playbooks can reuse other playbooks, by file path or URL (playbook spec v1.1.0). `meta.extend`
  builds on another playbook: its steps run first, yours are appended, and everything else you
  set overrides it. An `include:` step runs another playbook's steps at that point. The plan
  lists every source with its sha256. The playbook builder and the `create-playbook-agentry`
  skill support both.
- Playbook builder (`docs/playbook-builder/index.html`, on the docs site at `/playbook-builder/`):
  a single self-contained HTML page that loads a playbook (upload, drag and drop, or paste),
  shows it as a flow (Start → Inputs → steps → Done, with an inspector for the selected node,
  insert-on-connector, drag to reorder and keyboard navigation), edits Markdown prompts with a
  visual mode and RTL/LTR, checks it
  against the selected spec version, previews the plan, and downloads
  `<name>.v<version>-<YYMMDD>.yml`. No backend; supports every published spec version.
- Twenty example playbooks in `examples/playbooks/` for common AI-coding workflows: explore,
  plan, code and commit; TDD red-green-refactor; reproduce-first bug fix; code review with a
  critic pass; spec-driven feature; PRD to tasks; safe refactor; coverage boost; README and
  API docs; security audit; dependency upgrade; performance; onboarding; migration; release
  notes; CI setup; ADR; postmortem; and lint/type cleanup.
- Catalogs can list example playbooks in a new `playbooks` section (summary, raw `url`, spec,
  engines, tags). agentry's catalog lists all twenty examples. The CLI does not read this
  section yet, and older versions ignore it.
- The playbook builder's **Playbook catalog** button searches the catalog's playbooks by name,
  description or tag and opens one. The builder loads the catalog when the page opens. You can also deep-link with `?example=<name>` and choose
  another catalog with `?catalog=<url>` or a local JSON file.
- Playbook spec v1.0.0 (`docs/spec/playbook/v1.0.0.md`): the versioned, frozen reference for
  the `playbook: 1` file format, with an index of versions and the rules for changing it. The
  playbook plan now shows the spec version (`format  playbook: 1 (spec v1.0.0)`).
- `create-playbook-agentry` skill (`agentry add create-playbook-agentry`): your agent writes a
  playbook to the spec, validates it with `agentry playbook --dry-run`, and runs it only when
  asked. In dry-run mode it never runs a step.

### Changed

- **The script installers now need [Cosign](https://docs.sigstore.dev/cosign/system_config/installation/)
  on your PATH.** `install.sh` and `install.ps1` check the Sigstore signature of the release
  checksums and stop if Cosign is missing or the check fails. They only install releases that have
  a signed checksum file.
- The README is now a short landing page. Its long sections moved to new pages:
  `docs/install.md`, `docs/quickstart.md`, `docs/how-it-works.md`, `docs/skills.md` (including
  agentry's own skills, `use-agentry` and `create-playbook-agentry`) and `docs/faq.md`. The docs
  site nav is grouped into Getting started, Guides, Reference and Help.

## [0.4.0] — 2026-12-18

### Added

- `agentry playbook [ENGINE] FILE` runs a playbook: an ordered list of shell commands, agentry
  commands and agent prompts (sent headless to Claude Code or any CLI set under
  `engine_profiles`). Each step must exit 0 for the next to run. Variables (`{{NAME}}`) are
  checked and resolved before anything runs, the full plan is shown and confirmed (`--yes` for
  CI), and `--dry-run` runs nothing. String commands run with `sh -e` on macOS/Linux and as
  `.bat` files on Windows. See `docs/playbooks.md`.

## [0.3.7] — 2026-12-07

### Changed

- Git sources are now downloaded as shallow, single-ref clones: only the commit being
  installed (`--depth 1`), without other branches, tags or history. Set `full_clone: true`
  on a source (or `agentry source add --full-clone`) to keep the complete repo; switching an
  existing source to it unshallows the store clone on the next sync.

## [0.3.6] — 2026-11-19

### Fixed

- Catalog fetches from the prebuilt binaries no longer fail with `CERTIFICATE_VERIFY_FAILED`:
  when the bundled OpenSSL's CA path (baked in from the build machine) is missing, agentry
  falls back to the OS CA bundle. `SSL_CERT_FILE` still overrides.

## [0.3.5] — 2026-11-16

### Changed
- agentry starts much faster: about 0.2s per command instead of about 5s on macOS. Every
  installer (Homebrew, `install.sh`, `install.ps1`, the macOS `.pkg`, `.deb`, `.rpm`, the
  Windows installer and Scoop) now ships agentry as a folder (the `agentry` program and its
  `_internal/` libraries) instead of a single file that unpacked itself on every run. Update
  the way you installed it. `install.sh` puts the folder in `~/.local/lib/agentry` (or
  `AGENTRY_LIB_DIR`) and links `~/.local/bin/agentry` to it; the `.deb` / `.rpm` use
  `/usr/lib/agentry`. New release assets: `agentry-<version>-<os>-<arch>.tar.gz` for macOS
  and `agentry-<version>-windows-x86_64.zip`. The Linux `.tar.gz` now holds an `agentry/`
  folder instead of the bare binary. The bare single-file downloads are still published.
- The `use-agentry` skill now offers, once, to suggest a repo for the public catalog after you
  install a skill from a public repo the catalog doesn't list yet. When `gh` isn't installed or
  logged in, it gives you a prefilled GitHub issue link to submit yourself, instead of stopping.

### Fixed
- The fix-it hint for a tool skipped on OpenCode now suggests a `.ts` file next to the
  original. A tool added with `--path scripts/fmt.py` is pointed at `scripts/fmt.ts`, not
  `tools/fmt.ts`. `target_profiles` skip messages can use the new `{src_dir}` placeholder.

## [0.3.4] — 2026-11-15

### Changed
- Release signatures now use the standard Sigstore bundle format. Verify them with a recent cosign
  (2.6 or later, or 3.x), using the same `cosign verify-blob` command as before.
- agentry no longer writes Claude-format MCP servers into opencode.json, because OpenCode rejects
  the whole config file when it finds one. They're skipped with a warning, and any already
  installed are removed on the next sync. Ship an OpenCode-specific variant (for example
  `mcp/github-opencode.json`) to install an MCP server on OpenCode.
- `agentry add <ref>` on a component that's already declared now applies the options you pass
  (for example `--path`) and says `Updated …`; with nothing to change it says
  `already declared — no change` instead of a misleading `Added`. A generator change prints only
  the parts that changed. `--generate-setup` or `--produces` without `--generate-command` now
  exits 1 instead of being ignored.
- `agentry sync` re-runs a generator whose `generate:` spec was edited, even when its old outputs
  are present. It tracks the new `produces` paths and deletes old outputs the new spec no longer
  produces.

### Fixed
- Removing agentry's last OpenCode entry no longer leaves behind an `opencode.json` that holds
  only the `$schema` line OpenCode writes itself. If agentry created the file and nothing else
  was added, it's deleted.
- OpenCode tools now install as single files with their extension, as copies, so OpenCode loads
  them. Previously they were silently ignored, and a symlinked tool importing
  `@opencode-ai/plugin` broke every opencode command. Directory-style tools, which OpenCode can't
  load, are now skipped with a warning, as are single tool files OpenCode ignores (anything but
  `.ts` / `.js`). Hand edits to `.opencode/tools/*` are overwritten on sync.
- `target_profiles`: `expect.extension` accepts a list of suffixes. `on_mismatch: skip` on a
  `link` / `copy` rule needs a path check (`extension` or `file_only`), and is rejected on a
  `hook` / `mcp` rule using `link` / `copy`, where it could never fire.
- Catalog `namespaced` / `copy` flags now also apply to component types whose built-in default
  is a copy.

## [0.3.3] — 2026-11-15

### Fixed
- Removing agentry's last entry from a config section no longer deletes the section itself (for
  example an empty `"servers": {}`) when you created it; a section added by an older agentry
  version is now left empty (safe to delete by hand).

## [0.3.2] — 2026-11-15

### Fixed
- **Removing the last component no longer leaves an empty config file behind** when agentry
  created that file. For example, after the last MCP server is removed, `.mcp.json` (or
  `.codex/config.toml`, along with the `.codex/` folder agentry created) is deleted, and the
  removal prints `- remove .mcp.json (created by agentry, now empty)`. A file is kept if it
  existed before agentry wrote to it, or if anything else is left in it, such as your own entry
  or another key. Files from installs made by an earlier version are left alone, because agentry
  didn't record creating them.
- agentry no longer deletes empty folders it didn't create; folders left by installs from older
  versions stay after uninstall (safe to delete by hand).

## [0.3.1] — 2026-11-15

### Fixed
- **Windows scripts and CI no longer exit 1 on prompts.** On Windows, input redirected from `NUL`
  (or any input that ends immediately) looks like a terminal, so `agentry add`, the trust prompt,
  `target add` and `emit agents-md --agent` used to prompt and then fail. They now fall back to
  their non-interactive behaviour. `add` installs every component of the repo and says so:
  `` no input — installing all 2 component(s). To choose, use `agentry add two@name[,name]` or `--type <type>`. ``
  The trust prompt declines, and `target add` refuses the overlay unless you pass `--yes`.
  `emit agents-md --agent` writes nothing and exits 1 unless you pass `--yes`:
  `` Not writing AGENTS.md without confirmation. Re-run with `--yes` to apply. ``

### Changed
- **Prompts now need both input and output to be a terminal.** With output piped, as in
  `agentry add <repo> | tee log`, you couldn't see the prompt, so agentry no longer shows one:
  `add` installs every component, the trust prompt declines, and `target add` and
  `emit agents-md --agent` refuse unless you pass `--yes`. To choose components in a piped run,
  use `add <repo>@name[,name]` or `--type <type>`.

## [0.3.0] — 2026-11-14

### Upgrading from 0.2.x

Read these before you upgrade. Each one changes what an existing project gets on `sync`.

1. **Two agents with the same `name` no longer both install.** Claude Code only ever loaded one
   of them. Now the one listed first in `.agentry.yml` is kept, and on the first sync after
   upgrading the other is uninstalled once, with a `now comes from` line and a warning. An
   agent you wrote yourself always wins: a component agent with the same name is skipped and
   your file is never touched. Check `agentry doctor` after upgrading.
2. **Projects using marketplace plugins need agentry 0.3.0+ on every machine that syncs.** Older
   versions ignore the per-source `profiles:` key, flatten plugin command names
   (`/alpha:review` becomes `/review`), and leave plugin hooks that call `${CLAUDE_PLUGIN_ROOT}`
   broken or missing, even where `agentry status` reports them as ok.

### Added
- **Claude Code plugin marketplaces work as catalogs.** `agentry catalog add <name> <location>`
  accepts a marketplace folder, repo or tree URL, or a `marketplace.json` path or URL. Then
  `agentry search` lists its plugins and `agentry add <plugin>` installs one as an ordinary,
  lock-pinned source. Plugin commands are organised per plugin (`/alpha:review` on Claude), while
  its agents and skills install flat. Hooks that call `${CLAUDE_PLUGIN_ROOT}/…` scripts work
  through a per-source `profiles:` override.
  A marketplace `sha` pin is recorded as `pinned_by`. `agentry update` won't move it and says
  so, and re-running `add` takes the new pin. A plugin with nothing installable into your targets
  makes `add` exit 1 without changing anything. `npm`, `archive` and `command` plugin sources are
  skipped with a warning, and agentry tells you, but never runs, the `npm ci` a plugin may need.
  **Projects that use marketplace plugins need agentry 0.3.0 or later for everyone who syncs
  them.** An older agentry ignores `profiles:`, flattens the plugin's command names, and its
  plugin-root hooks don't run.

### Changed
- **Behavior change: two agents with the same name are now detected.** Claude Code identifies
  agents by the `name` in their frontmatter and loads only one per name, even when the files
  are at different paths or in different `<repo>/` folders. When two components ship an agent
  with the same name, the one listed first in `.agentry.yml` is kept and the other is skipped
  with a warning (Claude only ever loaded one of them). An agent that shares a name with an
  agent you wrote yourself is skipped, and your file is never touched. `agentry status` shows
  the skipped one as `missing` with the reason. agentry also warns about an agent with no
  `name` in its frontmatter, and about a name containing `:`. `agentry doctor` lists both as
  warnings. A new `identity` setting on
  `target_profiles` rules controls the name check (see the configuration reference).
- `agentry add` now prints its "Added …" summary after the sync output, so the last line you
  see confirms what was added. If a script parses `add`'s output, update it for the new order.
- Synthesized `target_profiles` keys are written to `.agentry.yml` in a fixed order. Expect a
  one-time reordering diff in `target_profiles` the next time agentry writes the file. Only key
  order changes: the order of `components:` and `sources:` is untouched.

## [0.2.0] — 2026-11-14

### Upgrading from 0.1.x

Read these before you upgrade. Each one changes what `sync` does to an existing project.

1. **Run `agentry sync` once before `agentry update`.** agentry now records what it wrote into
   config files. Entries an older version installed are verified on the first sync: matching
   ones stay managed, and anything else is left untouched and reported as drift.
   `agentry doctor` lists each one with its fix. Delete stale entries by hand, or keep yours
   with `agentry keep`.
2. **Hooks append to your own hooks** on the same event instead of replacing them.
   Uninstalling removes only agentry's hook groups.
3. **When two components install the same file or entry, the one listed first in
   `.agentry.yml` wins**, on every machine. Where a later-listed component had silently
   overwritten a file, the next sync switches it to the earlier one, so linked or copied
   content can change.
4. **An unknown target name is an error.** `sync`, `status`, `doctor`, and every command that
   edits `.agentry.yml` and syncs exit 1 and change nothing, and they suggest the closest
   name. (`catalog add`/`remove` still work, so you can install an overlay that defines the
   target.) A typo that used to silently uninstall the intended target's components now
   fails on purpose.
5. **A component's `targets:` only narrows the project's `targets:`.** A target the project
   doesn't list is skipped with a warning, and anything an earlier version installed there is
   removed on the next sync (agentry's own entries only).
6. **`agentry update NAME` updates only the named sources.** It used to update everything.
7. **Repeated warnings are summarised** into one line. Pass `-v` / `--verbose` for the full
   list, and add `-v` to scripts that parse warnings.
8. **Per-harness variants replace the canonical fragment on their target**, as documented.
   When a `hooks-cursor.json` or `mcp/<name>-opencode.json` is enabled from the same source
   as the canonical file, only the variant installs on that target now, and the canonical
   entry agentry had added there is removed.
9. **Claude plugin sources now follow their plugin.json `commands`/`agents` paths and inline
   hooks/MCP.** Check `agentry list` and `agentry doctor` after upgrading.
10. **`install.sh` / `install.ps1` copies from before 0.1.4 can't install new releases**,
    because the legacy `agy-*` release assets are gone. Download the current installer once,
    or update through Homebrew.

### Added
- **Format warnings for known cross-target mismatches.** agentry still installs components
  as-is. It now warns when the content visibly won't work in a target, and `agentry doctor`
  reports each case under a new `format` category, so `doctor --strict` fails on it. Built-in
  checks cover OpenCode MCP entries in Claude's shape (`args`/`env`, a string `command`, no
  `type`), Gemini commands that aren't `.toml`, Gemini hooks under Claude event names, and Gemini
  MCP entries with `type: "http"` + `url`, which Gemini reads as SSE (use `httpUrl`). Two or more
  warnings collapse into one summary line. `-v` prints them all.
- **`expect:` on `target_profiles` rules** sets the format check for one (tool, type) rule. If
  omitted, the built-in check is inherited, so a strategy-only override such as `copy` keeps the
  warnings. `expect: {}` drops it, and `expect: {…}` replaces it. Fields: `extension`, `events`,
  `require`, `types`, `forbid`, `values`, `reject`, `reject_hint`, `expects`.
- **`agentry keep <ref> [<target>:]<key>` and a per-component `keep:` list.** Use these to own
  a merged `mcp` or `hook` entry yourself, for example an MCP server you've customized. agentry
  stops writing, updating or removing that entry, and `status` shows it as `ok (kept)` instead
  of `drift`. The "edited" and "left in place" warnings, the upgrade warning and `agentry doctor`
  now suggest the exact `agentry keep …` command. It names only the targets where the entry
  drifted (`claude:github`), and uses the bare key only when the entry drifted on every target. A
  bare key also covers targets you add later, and agentry won't create the entry there. Disabling or removing the
  component leaves kept entries in place. To hand an entry back, remove it from `keep:` and
  delete your entry. If a hook pack's events depend on each other, keep or delete them together;
  agentry handles each entry independently.

### Changed
- **Behavior change: Claude Code plugin sources now follow their `.claude-plugin/plugin.json`.**
  For a source with a plugin.json and no `agentry.yaml`, `commands`/`agents` paths replace the
  default `commands/`/`agents/` scan, `skills` paths add to `skills/`, and `hooks`/`mcpServers`
  (paths or inline objects) add to `hooks/hooks.json`/`.mcp.json`. Inline objects become
  components named `plugin-hooks`/`plugin-mcp`. Previously agentry ignored plugin.json, so it
  could install files the author had excluded and miss ones they pointed elsewhere. Parts agentry
  can't install are skipped with a warning naming the source: unsupported keys such as
  `outputStyles`, missing or out-of-tree paths, inline commands/agents, and MCP bundles.
  `agentry doctor` lists these under `plugin`. Newly discovered components aren't enabled
  automatically, and an enabled component that's no longer provided is reported and removed as
  before. An `agentry.yaml` descriptor still takes precedence. **After upgrading, check
  `agentry list` and `agentry doctor`.**
- **Behavior change: when two components install the same entry or file, the one listed first
  in `.agentry.yml` now wins on every machine.** Previously the outcome depended on install
  order, and for files the later one silently overwrote the earlier. The other component is
  skipped for that file or entry with a warning, and `doctor --strict` fails on it. Reorder
  `components:` to choose the winner, and agentry swaps it over in the next sync with a one-time
  `… now comes from …` line. **On upgrade, a linked or copied file can change content:** where
  the later-listed component had overwritten a path, the next sync switches it to the
  earlier-listed one. Entries you edited by hand are never overwritten.
- **`sync`, `status`, `doctor` and `sync --frozen` work offline once a source is cloned.** If
  the commit pinned in `.agentry.lock` is already in the local `.agentry/` store, agentry no
  longer fetches from the remote. `agentry update a` doesn't fetch the sources you didn't name
  either. agentry fetches only when the pinned commit is missing locally. If the commit is gone
  from the remote too (for example after a force-push), agentry fails with a message that says
  so and suggests `agentry update <source>` to re-pin.
- **Behavior change: `agentry update <source>` now updates only the named sources.** It used to
  ignore its argument and update everything. Now `agentry update a b` re-resolves `a` and `b`
  only. Every other source keeps its pinned revision in `.agentry.lock` and its trust, and only
  the named sources' generators re-run. Bare `agentry update` still updates every source. A name
  can be a source in `.agentry.yml` or a transitive `url` dependency recorded only in the lock.
  There's one exception to "only the named sources": if a named source's new revision adds a
  dependency source that isn't in the lock yet, that source is resolved and installed too,
  because otherwise the update couldn't complete. An unknown name exits 1 and changes nothing (`unknown source 'aa' — did you mean 'a'? …`). If a
  named source's new revision needs a component that a still-pinned dependency doesn't provide,
  the update also exits 1 and changes nothing, and the message names the command to update both
  (`agentry update a b`).
- **Behavior change: a component's `targets:` now only narrows the project's `targets:`.** A
  target that is valid but not in the project's list is skipped with a warning that suggests
  `agentry target use <name>`. Earlier versions installed there anyway. If one did, the next
  sync removes that install and prints each removal. Only agentry's own entries are removed,
  and entries you added by hand stay. Related changes:
  `agentry emit triggers` writes no memory file for a target that isn't active, `agentry add`
  ignores inactive targets, and `agentry target list` shows a **Referenced but not active**
  group naming the components that point at each such target. A `generate` component whose
  targets are all inactive is skipped and its generator doesn't run. If one was installed into
  such a target before, the files it produced are deleted on the next sync. That's intended: it's
  the same removal as any other uninstall. And
  `agentry keep <ref> <target>:<key>` refuses an inactive target with exit 1. Two or more skips
  collapse into one summary line that points to `agentry doctor`.
- **Behavior change: an unknown target name is now an error, and nothing is changed.**
  `sync`, `install`, `update`, `status`, and every command that edits `.agentry.yml` and syncs
  refuse a target that has no built-in driver, `target_profiles` entry or overlay. That covers
  `add`, `remove`, `enable`, `disable`, `keep`, `source add`/`remove`, `init`, `target use`,
  `target add` and `import apm`. They exit 1, write nothing to disk or to `.agentry.yml`, and
  suggest the closest name:

  ```text
  target 'cladue' is not defined — did you mean 'claude'? Nothing was changed. Fix `targets:` in .agentry.yml, define it under target_profiles, or install a driver overlay (`agentry target list`, then `agentry target add cladue`).
  ```

  The same applies to a typo in one component's `targets:`. A config with a typo that used to
  run now fails on purpose: before, sync treated the typo as "no targets" and uninstalled the
  components of the target you meant. Fix the name, or define the target. `catalog add` and
  `catalog remove` still work, so you can install the overlay that defines it.
- **agentry's hooks now append to your own hooks on the same event; previously one could
  silently replace the other.** When a hook pack ships an event you already use, such as
  `PreToolUse` in `.claude/settings.json`, agentry adds its hook groups after yours. Your groups
  and their order are never touched. Removing or disabling a pack removes only its own groups.
  An identical group shipped by two packs is stored once and stays until the last of them is
  removed. If you edit or delete one of agentry's groups, sync reports it as `drift` and doesn't
  re-add it.
- **Behavior change: agentry no longer overwrites named config entries it didn't add.** This
  covers named entries such as MCP servers. Previously, when an `mcp` or `hook` component merged
  a key that already existed in the target file (`.mcp.json`, `.vscode/mcp.json`, …), agentry
  overwrote your entry, and removing the component later deleted it. Now sync leaves your entry
  unchanged and warns.
  On first install, the component is not merged into that file at all, so nothing is
  half-installed. Once a component is installed, a conflict holds back only that entry, and the
  component's other entries keep updating. `agentry status` shows the reason and
  `agentry doctor --strict` fails. If your entry is identical to the one the component ships,
  agentry uses yours and never removes it.
- **Hand edits to entries agentry installed are kept.** If you edit an entry agentry merged,
  sync keeps your version instead of reverting it, and reports it as `drift` in `status` and
  `doctor`. To get agentry's version back, delete the entry and run `agentry sync`.
- A config section that agentry merges into but that isn't an object (e.g. `"mcpServers": []`)
  is no longer replaced. The components that target it are skipped with a warning.
- `agentry status` now prints a reason under the table for each row that isn't `ok`, and
  `agentry doctor` shows that reason instead of always suggesting `agentry sync`.
- The install manifest moves to version 2 and is migrated automatically on the next sync. An
  older agentry can still read it, but downgrading is not supported.
- **Upgrading: run `agentry sync` once before `agentry update`.** On that first sync, agentry
  checks the config entries it installed in earlier versions. It keeps managing an entry only if
  the entry still matches what the component ships. It leaves any other entry untouched and
  reports it as `drift`, and it won't remove that entry later. If you run `update` first, entries
  from the old upstream version no longer match and can't be verified. Delete stale entries by
  hand.
- **CLI output change: repeated warnings are summarized.** When `sync`, `install`, `update` or
  `add` would print the same kind of warning two or more times, they now print one summary line
  instead. This affects:
  - components skipped on targets that don't support their type;
  - merged entries that differ from their source and were kept;
  - format mismatches;
  - component targets the project doesn't use;
  - keys in `keep:` with no entry on a target;
  - plugin sources that use features agentry doesn't install.

  A warning that occurs only once still prints in full. Every other warning still prints
  individually: refused merges, unparseable files, the trust gate, and unset `${VAR}`s. **To
  restore the previous full output, pass `--verbose` / `-v`.** If a script parses agentry's
  warnings, add `-v`.
- Warning lines from `sync`, `add` and `update` are no longer broken at the terminal width when
  output goes to a log or pipe. Each warning is one line, so it's easy to grep. In a terminal,
  long lines still wrap on screen.

### Removed
- Releases no longer publish the duplicate `agy-<version>-<target>` binaries, which 0.1.4 and
  0.1.5 shipped alongside `agentry-*` for compatibility. `install.sh` and `install.ps1` from
  0.1.4 onward already fetch `agentry-*`, so they're unaffected. A copy of either script older
  than 0.1.4 can't install new releases: download a fresh one. The `agy` command alias is
  unaffected, because it was never a release asset. Python installs get it from
  `[project.scripts]`, and the installers and packages create it as a link (or `.cmd` shim) to
  `agentry`.

### Fixed
- **Per-harness variants now replace the canonical fragment on their target, as documented.**
  This applies when an `mcp` or `hook` component has an enabled `<base>-<target>.json` variant
  from the same source, such as `mcp/github-opencode.json` next to `mcp/github.json`.
  Previously both installed into that target, so the variant collided with the canonical entry
  or the hook ran twice. Now only the variant installs there, and the other targets keep the
  canonical file. **Compatibility:** install results change if you use variants. The next sync
  removes the canonical entry agentry had added on that target and installs the variant, in a
  single sync. Entries you added by hand are left untouched. `agentry why <ref>` shows the
  routing, for example `opencode ← github-opencode.json (variant; replaces github.json)`.
- A component's `transform:` was dropped from `.agentry.yml` when the component was added through
  the Python config API (`ConfigStore.add_component`). A `transform:` you write by hand in
  `.agentry.yml` was not affected, and is kept when agentry commands rewrite the file.

## [0.1.5] — 2026-09-09

### Added
- `agentry target use <name>` — activate a target (built-in, or already defined via
  `target add` / hand-written `target_profiles`) for the current project: adds it to
  `targets:` in `.agentry.yml` and syncs. Idempotent — a no-op if already active.
- `agentry target drivers` — list agentry's built-in target drivers (`claude`, `opencode`,
  `cursor`, `codex`, `gemini`, `windsurf`, `kimi`, `copilot`, `kiro`, `agents`).
- `agentry init -t <name>` is now safe to re-run on an already-initialized project: it adds
  the given target(s) to the existing `.agentry.yml` and syncs, instead of erroring with
  "Already initialized". **Behavior change:** running bare `agentry init` (no `-t`) on an
  already-initialized project now prints an informational message and exits **0** instead
  of exiting 1.

## [0.1.4] — 2026-09-03

### Added
- **`agentry` is now the CLI's canonical command name**, alongside a new short alias
  `agyx`. `agy` still works, but it is *also* the command for Google's Antigravity CLI —
  when both are installed, PATH order silently decides which one runs. agentry now prints a
  one-line notice on stderr if it is invoked as `agy` while PATH resolves `agy` elsewhere
  (silence it with `AGENTRY_NO_COLLISION_WARN`), and `agentry doctor` reports the conflict
  as a check. Every install channel ships all three names.
- `--version` / `-V` on the root command. The bug-report template already asked for
  `--version`, which errored — version was only available as a subcommand.
- `agentry init` now registers agentry's curated catalog by default (name `agentry`, pointing at
  `https://raw.githubusercontent.com/OpenTechIL/agentry/refs/heads/main/registry/repositories.json`),
  so `agentry add arckit` and friends resolve on a fresh install with no `agentry catalog add`
  step. Opt out with `agentry init --no-default-catalog`; drop it later with
  `agentry catalog remove agentry`.
- New docs: `docs/config-reference.md` (every `.agentry.yml` key), `docs/authoring.md`
  (component repos, descriptors, catalog entries) and `docs/troubleshooting.md`.

### Changed
- Release assets are named `agentry-<version>-<target>`. A byte-identical copy is published
  under the old `agy-` name for this release only, because `install.sh`/`install.ps1`
  shipped before this version fetch that name when self-updating; both installers now try
  the current name first and fall back.
- Homebrew installs `Formula/agentry.rb`; `brew install OpenTechIL/tap/agy` keeps working
  as a tap alias.
- User-facing hints interpolate the command name you actually invoked, so an `agyx` user is
  no longer told to run `agy`. Text agentry *writes to disk* keeps the canonical name, so
  generated files stay byte-stable however the tool was invoked.
- `.agentry.yml` writes no longer fold long scalars onto a continuation line (ruamel width),
  keeping catalog URLs on one line.
- Tooling: mypy is now configured and runs in CI and pre-commit (the codebase was
  pervasively annotated but had no checker); 16 missing signatures are annotated, starting
  with `Driver.strategy`, whose `| None` return callers already branched on. ruff gains
  `S` (bandit), `BLE`, `RUF100` and `C901` — the existing `# noqa: S310/S603/BLE001`
  comments suppressed rules that were never selected, so they claimed a check that wasn't
  happening. Coverage is gated at 85% (previously measured and ignored). CI adds a macOS
  and a Windows job, since symlinks are the default install strategy and only Ubuntu was
  tested. ruff is pinned to one version in both CI and pre-commit, which previously
  disagreed despite a comment claiming otherwise.
- Internal: `compute_desired` returned a bare 6-tuple from 153 lines; it now returns a
  named `DesiredPlan` and the strategy dispatch is its own function. Catalog loads are
  memoized per process — `find_repo`/`list_repos`/`find_target`/`list_targets` each looped
  over every catalog, so one command re-fetched the same URL three or four times. The
  repo-basename derivation existed in four copies and is now one (`naming.py`). Added
  direct tests for the installer primitives, `envscan` and the `Driver` abstraction, which
  were only ever exercised transitively.
- The module map is maintained in `docs/architecture.md` §8 only. `AGENTS.md` and
  `CONTRIBUTING.md` link to it; their own copies had drifted and are gone.

### Fixed
- **Path confinement.** `target_profiles` / catalog-overlay `dest` and `file` values were
  never validated, unlike `Component.path`. Since `Path(root) / "/abs"` discards `root`, a
  catalog could write outside the project. They are now validated at parse time and
  re-checked at the filesystem boundary by every installer. The relative-path check is also
  cross-platform now (it previously missed `C:\…` and UNC paths).
- **`repo_basename` mishandled Windows paths.** It split only on `/`, so a local source
  path like `C:\Users\me\hooksrc` came back whole — and a `link+merge` `dest` template of
  `.claude/hooks/agentry/{repo}@{ref}/{name}` expanded to a destination outside the project.
  The new path-confinement guard turned that into a loud refusal instead of a mangled
  install path, and the new Windows CI job surfaced it. Also fixed the same class in
  transitive dependency-source synthesis.
- **Explicit UTF-8 for every file read and write.** `Path.read_text()` / `write_text()`
  without an `encoding` use the platform locale, so content containing non-ASCII (the em
  dashes in `CHANGELOG.md` and in `emit triggers` output) round-tripped incorrectly on
  Windows. All ~190 call sites in the suite, plus `scripts/bump.py` and one in `cli.py`,
  now pass `encoding="utf-8"`.
- **`git clone` URL allowlist.** A source URL from a catalog went straight to `git clone`,
  and git's `ext::` transport executes a shell command at clone time.
- **`agentry target add` asks before applying.** It previously fetched a remote driver
  overlay, merged it into `.agentry.yml` and synced with no confirmation. It now prints the
  destinations the overlay will write to and prompts (`--yes` for CI).
- **Timeouts.** The catalog fetch and all three subprocess call sites (`git`, generator
  commands, the transform agent CLI) were unbounded, so an unreachable host hung the CLI
  with stdout captured and nothing on screen. Catalog responses are also size-capped, and
  the scheme is re-checked after redirects.
- Documentation accuracy: the contributor quickstart cloned a non-existent org
  (`opentech/agentry`); CONTRIBUTING described a `release.yml` PyPI workflow that no longer
  exists; `AGENTS.md` said seven built-in agents (there are nine) and omitted `tomlkit` from
  the runtime deps; README claimed Windows "falls back to copies automatically" for symlinks
  (it does not — see Troubleshooting), called Cursor "rules-only" (it supports MCP),
  documented `source add NAME URL` without `--local`, promised a pipx route it never showed,
  said "three ways" above four items, and omitted eight real commands including
  `agentry remove`, which it cites twice as a headline guarantee. Dead cross-document
  anchors are fixed, and the two em-dash headings that slugified differently on GitHub and
  MkDocs no longer do.

## [0.1.3] — 2026-07-14

### Fixed
- Dead-placeholder env scan (`envscan.unset_env_refs`) no longer flags `${…PLUGIN_ROOT}`
  variables as unset. They are host-injected and rewritten by the `link+merge` path, so the
  generic "set it before your agent runs" advice was a false positive when a link+merge hook
  is resolved by discovery to a file (raw `${CLAUDE_PLUGIN_ROOT}` seen before rewrite). The
  plain-`merge` path still warns about them via `plugin_root_refs`.
- `superpowers` catalog entry now carries a `claude` hook `target_profiles` rule
  (`link+merge` with `${CLAUDE_PLUGIN_ROOT}/hooks` → `${CLAUDE_PROJECT_DIR}/.claude/hooks/…`
  rewrite). Without it, installing `superpowers` merged a plugin-only `${CLAUDE_PLUGIN_ROOT}`
  command into `.claude/settings.json`, which Claude Code rejects at startup with a
  `SessionStart` hook error.

### Added
- `agy emit triggers` — registers a **skill-trigger** block (each installed skill's name →
  its `SKILL.md` `description`, i.e. *when to auto-invoke it*) into every active target's
  memory file (`.claude/CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, …). Teaches harnesses that don't
  auto-load skills when to reach for an agentry-managed skill. Writes only a marker-delimited
  block (hand-authored content preserved), is idempotent, and supports `--check` for CI and
  `-o FILE` to target a single file. Backed by a new `TargetSpec.memory_file` (declared per
  built-in driver) — the repo's first markdown merge, alongside the existing JSON config merges.
- Defensive guard in the plain-`merge` hook path (`reconcile.py`): when a hook fragment
  still references a `${…PLUGIN_ROOT}` variable after filtering, `agy sync` now emits a
  warning pointing at the `link+merge` profile fix instead of silently installing a hook
  the harness rejects. Backed by a new `link_merge.plugin_root_refs()` helper.
- Standalone `agy` binaries for Windows, macOS, and Linux, built with PyInstaller
  and attached to each GitHub Release (`release-binaries.yml`), plus `install.sh` /
  `install.ps1` one-line installers that download and checksum-verify the binary.
- `scripts/bump.py X.Y.Z` to bump the version across `pyproject.toml`,
  `src/agentry/__init__.py`, and `CHANGELOG.md`, then commit and tag in one step.
- `agy catalog add-repo <git-url> [name]` to author entries in a curated catalog
  (`registry/repositories.json` by default, `--file` to override). Writes a minimal
  `summary` + `source` entry; `--discover` clones the repo and pre-fills `expose` from
  discovered components. A `…/tree/<ref>/<subdir>` URL infers `ref`/`subdir`, and the name
  defaults to the repo basename. New `registry.parse_repo_url` and `registry.add_entry`
  helpers back the command.
- `agy add <repo>@name[,name]` to install only selected components from a catalog repo,
  and `--type/-T` (repeatable: skill/agent/command/hook/mcp) to filter a catalog install by
  component type. A bare `agy add <repo>` opens an interactive picker in a TTY and installs
  everything otherwise.
- Path templating for link+merge profile destinations: `{name}`, `{source}`, `{repo}`
  (repo basename), and `{ref}` (git ref, `/` flattened to `-`). Lets a profile namespace
  linked dirs per repo+ref, e.g. `.claude/hooks/agentry/{repo}@{ref}/{name}`, instead of
  colliding on `{name}`.
- Contributor onboarding in the README: a Contributing section (dev setup, PR/CI
  expectations, the idempotency/safety rule) and a Code of Conduct link.
- `ponytail` and `caveman` catalog entries in `registry/repositories.json`
  (minimal-code guidance and output-compression skills).

### Changed
- Renamed the catalog command surface for clarity: the consumer group `agy repo`
  (`add`/`remove`/`list`) is now `agy catalog`, and catalog authoring is the
  `agy catalog add-repo` subcommand — sitting beside `agy catalog add` (register a catalog to
  consume) vs `agy catalog add-repo` (author an entry). Hard rename — the old `repo`/`registry`
  command names are gone. The internal `repositories:` config key, `Registry` model, and
  `registry.py` module keep their names.
- Consolidated the skill-registry and repository-catalog systems into a single catalog:
  `repositories.json` / `repositories:` / `agy catalog` is now the only name-based resolution
  path. `agy add <name>` resolves a repo from the configured catalogs.
- `agy search` now searches catalog repositories (name/summary) instead of registry skills.
- Migrated the starter `ui-ux-pro-max` and `graphify` entries into
  `registry/repositories.json` as `expose` entries (carrying their `path`/`generate`).
- Reworked `link_merge.rewrite_fragment` to take an already-expanded `rewrite_to` prefix;
  the caller (`reconcile`) now owns placeholder substitution via `_link_merge_vars`/`_expand`.
- Docs CI now builds on pull requests too (strict, no deploy) so broken links/anchors are
  caught before merge; deploy to GitHub Pages is gated to pushes on `main`. The build uses
  `uv run --extra docs` (pinned `mkdocs-material<10` in `pyproject.toml`) instead of an
  unpinned inline dependency, and `mkdocs.yml` promotes `links.not_found`/`links.anchors`
  to warnings so `--strict` fails on dead internal links and missing anchors.
- Python install instructions in the README and the `uv tool install agentry` fallback
  hints in `install.sh`/`install.ps1` now use the git source
  (`git+https://github.com/OpenTechIL/agentry`) instead of the unpublishable PyPI name.

### Fixed
- Broken CI badge and links in the README: the badge image, `uvx --from git+…`
  install command, "File an issue" link, and `git clone` URL all pointed at the
  wrong GitHub org (`opentech/agentry`), so the badge and links 404'd. Corrected
  all four to the real repo path `OpenTechIL/agentry`.
- Docs `mkdocs build --strict` failure: `commands.md` linked to `../README.md` (outside
  `docs_dir`, unresolvable) and a heading anchor with a stray double hyphen. Pointed the
  README link at its GitHub URL, corrected the anchor, and added `commands.md` to the nav.
- Per-harness hook/MCP fragments are now routed only to their matching target. A repo
  shipping tool-specific variants side by side (e.g. superpowers' `hooks/hooks.json`,
  `hooks/hooks-cursor.json`, `hooks/hooks-codex.json`) no longer merges the Cursor/Codex
  variants into Claude's `.claude/settings.json` — previously Cursor's camelCase
  `sessionStart` (which Claude Code rejects) and Codex's colliding `SessionStart` leaked
  in. Discovery tags a `<base>-<harness>` fragment with its harness (`discovery.harness_suffix`,
  `KNOWN_HARNESS_SLUGS`); reconcile skips variants whose harness isn't the target. As
  defense-in-depth, hook events outside `CLAUDE_HOOK_EVENTS` are dropped from Claude's
  settings with a warning. The fix self-heals affected projects on the next `agy sync`,
  and `agy add` no longer records foreign-harness variants for inactive targets.
- A changed link+merge `dest` template now removes the stale symlink at the old path during
  reconcile, instead of leaving an orphaned link behind.
- `registry.add_entry` writes catalog JSON with `ensure_ascii=False`, keeping non-ASCII
  characters (e.g. an em-dash in a summary) literal rather than escaping them to `\uXXXX`.

### Removed
- PyPI distribution: deleted the `release.yml` publish workflow and the PyPI version
  badge. The name `agentry` is owned by an unrelated PyPI project, so publishing was
  impossible; standalone binaries (`release-binaries.yml`) + `install.sh`/`install.ps1`
  are now the sole distribution channel.
- The skill registry: `registry/skills.json`, the `registries:` config key, the
  `agy registry` command group, the `RegistrySkill`/`RegistryIndex` models, the
  `load_index`/`find`/`list_skills` resolver functions, and the
  `add_registry`/`remove_registry` config mutators.
