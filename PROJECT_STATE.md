# Project state

- Release validation checks tag format, ancestry on `main`, and the push CI result for the tagged commit before building. Manual dispatch remains a dry run.
- GitHub and Homebrew publishing use separate approval environments. Repository administrators still need to apply the rulesets and protections in [release repository setup](packaging/README.md#release-repository-setup).
- Verified with the release workflow, version bump, and Homebrew renderer tests plus targeted Ruff checks. GitHub-hosted deployment was outside the verification scope.
- Install scripts and Homebrew formula generation require Sigstore verification of the checksum manifest against the exact release tag and GitHub Actions issuer. Installers need Cosign on PATH, and the devcontainer feature provisions a digest-pinned verifier when needed.
- Verified the published v0.3.7 manifest with Cosign and rejected signer, issuer, tag, and manifest tampering. The Windows installer smoke test was updated for CI and was outside local verification.
- Release packaging pins nFPM 2.41.3 and Inno Setup 6.7.4 to upstream SHA-256 digests. The isolated build pins Hatchling and its transitive dependencies, including editables, and requires build hashes with uv 0.13.15.
- Verified both upstream installer downloads against their pinned digests, the Linux tamper rejection, the frozen PyInstaller environment, and the targeted release/version tests. Native package builds were outside local verification.
- CI scans locked runtime and build dependencies on PRs, main pushes, and daily. Releases require a fresh scan with pinned Grype before building. The live scan reported two non-blocking setuptools advisories. Verified with 23 targeted tests.
- Final integration passed with 1,087 tests and 92.06% coverage, full Ruff and mypy, actionlint, PowerShell parsing and signature rejection, a fresh dependency scan, and Linux wheel, executable, DEB and RPM builds. The published Linux installer succeeded with digest-pinned Cosign. Updated legacy installer fixtures and the documentation entry points for the Cosign prerequisite. Hosted Windows and macOS packaging and GitHub deployment protections remain unverified.
