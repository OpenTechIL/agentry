# Project state

- Release validation checks tag format, ancestry on `main`, and the push CI result for the tagged commit before building. Manual dispatch remains a dry run.
- GitHub and Homebrew publishing use separate approval environments. Repository administrators still need to apply the rulesets and protections in [release repository setup](packaging/README.md#release-repository-setup).
- Verified with the release workflow, version bump, and Homebrew renderer tests plus targeted Ruff checks. GitHub-hosted deployment was outside the verification scope.
- Install scripts and Homebrew formula generation require Sigstore verification of the checksum manifest against the exact release tag and GitHub Actions issuer. Installers need Cosign on PATH, and the devcontainer feature provisions a digest-pinned verifier when needed.
- Verified the published v0.3.7 manifest with Cosign and rejected signer, issuer, tag, and manifest tampering. The Windows installer smoke test was updated for CI and was outside local verification.
