# Example playbooks

Twenty ready-to-run [agentry playbooks](../../docs/playbooks.md) for common AI-coding
workflows, written to [playbook spec v1.0.0](../../docs/spec/playbook/v1.0.0.md). Each is
listed in agentry's catalog (`registry/repositories.json`, under `playbooks`), so the
[playbook builder](../../docs/playbook-builder/index.html) can search them and open one with
**Examples**.

```bash
agentry playbook claude examples/playbooks/tdd-red-green-refactor.playbook.yml --dry-run
agentry playbook claude examples/playbooks/tdd-red-green-refactor.playbook.yml \
  --var FEATURE="parse ISO-8601 durations" --var TEST_CMD="pytest -q"
```

Every example follows the same rules:

- **Prompts edit files; `run` steps run commands.** The built-in `claude` engine runs with
  `--permission-mode acceptEdits`, which lets it edit files but not run shell commands. Tests,
  checks and commits are therefore separate `run` steps.
- **Verify after every prompt.** A prompt succeeds when the engine exits 0, so each important
  prompt is followed by a `run` check (`test -s <file>`, the test suite, the linter).
- **Fix loops are written out.** A failing test run (`continue_on_error: true`) saves its output
  to a file. The next prompt reads that file and fixes the failures, and a final test run must pass.
- **Scratch notes go in `.playbook/`.** Add it to `.gitignore`. Commit steps exclude it.
- `run` strings use POSIX `sh` (`mkdir -p`, `test`, `if … then`), so the examples target
  macOS and Linux.

| Playbook | What it does |
|---|---|
| [explore-plan-code-commit](explore-plan-code-commit.playbook.yml) | Explore, plan, implement, test and commit one change |
| [tdd-red-green-refactor](tdd-red-green-refactor.playbook.yml) | Red, green, refactor; tests are committed before the code |
| [bug-fix-reproduce-first](bug-fix-reproduce-first.playbook.yml) | Root-cause a bug, reproduce it in a test, then fix it minimally |
| [code-review-critic](code-review-critic.playbook.yml) | Review the branch diff, then verify each finding with a critic pass |
| [spec-driven-feature](spec-driven-feature.playbook.yml) | Requirements, design and tasks first, then implement from the tasks |
| [prd-to-tasks](prd-to-tasks.playbook.yml) | Product idea to PRD, critique, technical plan and task breakdown |
| [safe-refactor](safe-refactor.playbook.yml) | Characterization tests first, then a behavior-preserving refactor |
| [test-coverage-boost](test-coverage-boost.playbook.yml) | Find untested code paths and add meaningful tests for them |
| [readme-and-docs](readme-and-docs.playbook.yml) | Generate an accurate README and CONTRIBUTING guide from the codebase |
| [api-docs-openapi](api-docs-openapi.playbook.yml) | Generate an OpenAPI spec and an API reference from the route code |
| [security-audit](security-audit.playbook.yml) | Dependency audit plus OWASP-style code review, verified by a critic |
| [dependency-upgrade](dependency-upgrade.playbook.yml) | Plan and apply dependency upgrades, then fix breakage until green |
| [performance-investigation](performance-investigation.playbook.yml) | Benchmark, analyze hot spots, optimize, verify and re-measure |
| [codebase-onboarding](codebase-onboarding.playbook.yml) | Architecture overview, AGENTS.md and onboarding guide, with agentry set up |
| [incremental-migration](incremental-migration.playbook.yml) | Plan a migration and move one tested batch at a time |
| [release-notes-changelog](release-notes-changelog.playbook.yml) | Changelog entry and release notes from the git history |
| [ci-pipeline-setup](ci-pipeline-setup.playbook.yml) | GitHub Actions workflow for lint, test and build, matched to the stack |
| [architecture-decision-record](architecture-decision-record.playbook.yml) | Research, draft and challenge an ADR for a technical decision |
| [incident-postmortem](incident-postmortem.playbook.yml) | Blameless postmortem with timeline, root cause and action items |
| [lint-and-type-cleanup](lint-and-type-cleanup.playbook.yml) | Fix all lint and type-check errors at the cause, then require both green |

## Adding an example

1. Add `<name>.playbook.yml` here. `meta.name` must equal `<name>`. Cite the spec in the header
   comment.
2. Add a `playbooks.<name>` entry to `registry/repositories.json`: `summary` (= `meta.description`),
   the raw `url` on `main`, `spec`, `engines` and `tags`.
3. `uv run pytest tests/test_example_playbooks.py` checks that the file loads, that its
   references resolve, and that the catalog entry matches the file.
