# Install

Pick whichever line matches your setup. All of them give you the same `agentry` command.

## The quickest way (no Python needed)

Install [Cosign](https://docs.sigstore.dev/cosign/system_config/installation/) and make it
available on your PATH before running either script installer.

**macOS / Linux:**

```bash
curl -fsSL https://raw.githubusercontent.com/OpenTechIL/agentry/main/install.sh | sh
```

**Windows (PowerShell):**

```powershell
irm https://raw.githubusercontent.com/OpenTechIL/agentry/main/install.ps1 | iex
```

This downloads the right binary for your OS and CPU from the
[latest release](https://github.com/OpenTechIL/agentry/releases/latest), verifies its
checksum against a Sigstore-verified `SHA256SUMS.txt`, and installs it to `~/.local/bin` (macOS/Linux) or
`%LOCALAPPDATA%\Programs\agentry` (Windows).

Check it worked:

```bash
agentry --version
```

If that says "command not found", the install directory isn't on your `PATH` — the
installer prints the exact line to add.

<details>
<summary><b>Optional environment variables</b></summary>

- `AGENTRY_VERSION=<version>` — install a specific release with a signed checksum manifest.
- `AGENTRY_INSTALL_DIR=<dir>` — where the `agentry` command goes (default `~/.local/bin`).
- `AGENTRY_LIB_DIR=<dir>` — where its program folder goes (`install.sh` only; default
  `lib/agentry` next to the install dir, so `~/.local/lib/agentry`).

</details>

## Package managers

```bash
brew install OpenTechIL/tap/agentry   # macOS / Linux
```

The Homebrew tap is refreshed automatically on every release, so `brew upgrade agentry`
always tracks the latest version. On Windows, use the
[`install.ps1` one-liner](#the-quickest-way-no-python-needed), the `.exe` installer below, or
the [Python install](#if-youre-a-python-user).

## Double-click installers and native packages

Grab the matching asset from the
[latest release](https://github.com/OpenTechIL/agentry/releases/latest) (`<version>` is
the release you downloaded, without the leading `v`):

| Platform | Asset | How to install | Lands at |
|---|---|---|---|
| macOS (Apple Silicon) | `agentry-<version>-macos-arm64.pkg` | double-click | `~/.local/bin/agentry`, linked to `~/.local/lib/agentry/` (per-user, no admin) |
| macOS (Intel) | `agentry-<version>-macos-x86_64.pkg` | double-click | `~/.local/bin/agentry`, linked to `~/.local/lib/agentry/` (per-user, no admin) |
| Windows | `agentry-<version>-windows-x86_64-setup.exe` | double-click | `%LOCALAPPDATA%\Programs\agentry` (adds to PATH) |
| Debian/Ubuntu | `agentry_<version>_amd64.deb` | `sudo apt install ./agentry_<version>_amd64.deb` | `/usr/bin/agentry`, linked to `/usr/lib/agentry/` |
| Fedora/RHEL | `agentry-<version>-1.x86_64.rpm` | `sudo dnf install ./agentry-<version>-1.x86_64.rpm` | `/usr/bin/agentry`, linked to `/usr/lib/agentry/` |
| Any (manual) | `agentry-<version>-<os>-<arch>.tar.gz` / `.zip` | unpack, run `agentry/agentry` | wherever you unpack it; keep the `agentry/` folder together |

The macOS `.pkg` adds `~/.local/bin` to your `PATH` for you. Every installer ships agentry as a
folder (the `agentry` program and its `_internal/` libraries), which starts in about 0.2s. The
bare `agentry-<version>-<os>-<arch>` single-file download is still there, but it unpacks itself
on every run, so each command takes a few seconds longer.

**Expect a security warning on first run.** Every release asset is
[signed with cosign](https://github.com/OpenTechIL/agentry/blob/main/packaging/README.md#signing--cosign-keyless-sigstore)
for verifiable provenance, but the binaries aren't OS-notarized — so macOS Gatekeeper and
Windows SmartScreen will flag them. Allow it via **System Settings → Privacy & Security**
(macOS) or **More info → Run anyway** (Windows).

## If you're a Python user

```bash
uv tool install git+https://github.com/OpenTechIL/agentry   # recommended
pipx install git+https://github.com/OpenTechIL/agentry      # same, via pipx
```

Or run it once without installing anything:

```bash
uvx --from git+https://github.com/OpenTechIL/agentry agentry --help
```

There's no PyPI package — the name `agentry` on PyPI belongs to an unrelated project — so
every Python route installs from git.

## In a devcontainer or Codespace

A [devcontainer Feature](https://github.com/OpenTechIL/agentry/blob/main/packaging/devcontainer) installs agentry and runs
`agentry sync --frozen` when the container is created, so a fresh Codespace comes up with
every agent component already in place. See [packaging/README.md](https://github.com/OpenTechIL/agentry/blob/main/packaging/README.md) for
how each channel is wired to releases.

## A note on the command name

The command is **`agentry`**. Two short aliases are installed alongside it: `agyx` and
`agy`.

`agy` is *also* the command for Google's Antigravity CLI. If you have both tools installed,
whichever comes first on your `PATH` wins — silently. So **prefer `agentry` or `agyx`**.
`agentry doctor` will tell you if it detects the clash, and
[Troubleshooting](troubleshooting.md#the-agy-command-runs-the-wrong-tool) explains how
to check.

## Updating agentry

This is about the CLI itself — not a project's targets (for that, see `agentry target use`
in [Targets (drivers & driver overlays)](commands.md#targets-drivers-driver-overlays),
and `agentry update` for component sources). Re-run whichever install method you used
originally:

| How you installed it | How to update |
|---|---|
| `install.sh` / `install.ps1` | Re-run the same curl/`irm` one-liner — it always fetches the latest release and replaces the existing install in place. |
| Homebrew | `brew upgrade agentry` |
| `.pkg` / `.exe` / `.deb` / `.rpm` | Download the newer asset from the [latest release](https://github.com/OpenTechIL/agentry/releases/latest) and install it the same way — it replaces the previous version. |
| `uv tool install` | `uv tool upgrade agentry` (falls back to `uv tool install --reinstall git+https://github.com/OpenTechIL/agentry` if it doesn't pick up new commits) |
| `pipx` | `pipx upgrade agentry` |

Check the result with `agentry --version`.

Next: the [quickstart](quickstart.md).
