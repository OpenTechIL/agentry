#!/bin/sh
# devcontainer Feature install script: install the agentry CLI system-wide.
# Runs at image build, so it only installs the binary; the frozen sync happens via the
# feature's postCreateCommand once the workspace is mounted.
set -e

# Devcontainer passes options as uppercased env vars; VERSION defaults to "latest".
export AGENTRY_VERSION="${VERSION:-latest}"
# Install onto a system PATH location so every user in the container gets `agentry`.
export AGENTRY_INSTALL_DIR="/usr/local/bin"

echo "Installing agentry version='${AGENTRY_VERSION}' to ${AGENTRY_INSTALL_DIR}…"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

if ! command -v cosign >/dev/null 2>&1; then
  case "$(uname -m)" in
    x86_64|amd64) ;;
    *) echo "No prebuilt Linux agentry binary for this architecture" >&2; exit 1 ;;
  esac
  # Pin the verifier independently of the agentry release it will verify.
  curl -fsSL https://github.com/sigstore/cosign/releases/download/v3.1.6/cosign-linux-amd64 \
    -o "$tmp/cosign"
  (cd "$tmp" && printf '%s  cosign\n' '318a99ade4156a0c4113aa983b46c0a0830fa7896a096c63121ee47b610a94c6' \
    | sha256sum -c -)
  chmod +x "$tmp/cosign"
  export PATH="$tmp:$PATH"
fi

curl -fsSL https://raw.githubusercontent.com/OpenTechIL/agentry/main/install.sh -o "$tmp/install.sh"
sh "$tmp/install.sh"

agentry version
