# Project state

- Release validation checks tag format, ancestry on `main`, and the push CI result for the tagged commit before building. Manual dispatch remains a dry run.
- GitHub and Homebrew publishing use separate approval environments. Repository administrators still need to apply the rulesets and protections in [release repository setup](packaging/README.md#release-repository-setup).
- Verified with the release workflow, version bump, and Homebrew renderer tests plus targeted Ruff checks. GitHub-hosted deployment was outside the verification scope.
