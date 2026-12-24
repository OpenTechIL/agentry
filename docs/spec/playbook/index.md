# Playbook spec

The versioned definition of the agentry playbook file format.

**Current version: [v1.1.0](v1.1.0.md)** (file format `playbook: 1`, agentry ≥ 0.5.0)

Link to a specific version, not to this page, when you need a stable reference: the skill
`create-playbook-agentry`, catalogs and other tools cite
`https://github.com/OpenTechIL/agentry/blob/main/docs/spec/playbook/v1.1.0.md`.

## Versions

| Spec | File format | agentry | Date | Changes |
|---|---|---|---|---|
| [1.1.0](v1.1.0.md) | `playbook: 1` | ≥ 0.5.0 | 2026-12-24 | `meta.extend` builds on another playbook; `include` steps run the steps of another playbook. Both take a file path or URL. |
| [1.0.0](v1.0.0.md) | `playbook: 1` | ≥ 0.4.0 | 2026-12-19 | First published spec. Describes the format shipped in agentry 0.4.0. |

## Versioning

The spec has a SemVer version, `MAJOR.MINOR.PATCH`. It is separate from agentry's version and
from a playbook's own `meta.version`.

| Change | Bump | `playbook:` value |
|---|---|---|
| A file that was valid becomes invalid, or a valid file runs differently | **MAJOR** | goes up by one (`1` → `2`) |
| A new optional key or a new built-in variable; every old file stays valid and runs the same | **MINOR** | unchanged |
| Wording, examples or clarifications; no change to what is valid or how it runs | **PATCH** | unchanged |

### How to change the spec

1. **Never edit a published version file.** Copy the current one to a new file named after
   the new version, e.g. `v1.1.0.md` → `v1.2.0.md`, and edit the copy. Typo and broken-link
   fixes are the only edits allowed in an old file.
2. In the new file, update the header table: version, date, minimum agentry, and set the old
   file's **Status** to `Superseded by vX.Y.Z` (the one edit allowed in an old file besides typos).
3. Add a row to the **Versions** table above and change **Current version**.
4. Update `SPEC_VERSION` in `src/agentry/playbook/schema.py`. For a MAJOR change, also add the new
   format to `SUPPORTED_FORMATS`.
5. Update the `create-playbook-agentry` skill to cite the new version file.
6. Add the version to the `#spec-registry` block in `docs/playbook-builder/index.html` (and teach
   the builder any new keys). Set the old entry's `status` to `superseded`.
7. Add a line to `CHANGELOG.md`.

`tests/test_playbook_spec.py` checks that the current version file exists, that it documents
every key the code accepts, that the skill cites it, and that the builder lists every version.

## Visual builder

The [playbook builder](../../playbook-builder/index.html) edits playbooks in the browser and supports
every version listed above. It picks the version from the file's `# spec vX.Y.Z` comment, or the
newest version for its `playbook:` format.
