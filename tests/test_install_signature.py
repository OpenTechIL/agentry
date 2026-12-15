"""Exercise the POSIX installer without networking or writing to the user's install."""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

import pytest

INSTALLER = Path(__file__).resolve().parents[1] / "install.sh"
ASSET = "agentry-1.2.3-linux-x86_64"


@pytest.mark.skipif(os.name == "nt", reason="POSIX installer")
@pytest.mark.parametrize(
    "failure",
    ["", "missing-bundle", "wrong-signer", "wrong-tag", "wrong-issuer", "tampered", "wrong-asset"],
)
def test_install_requires_verified_manifest(tmp_path, failure):
    tools = tmp_path / "bin"
    tools.mkdir()
    payload = b"#!/bin/sh\nexit 0\n"
    (tmp_path / ASSET).write_bytes(payload)
    (tmp_path / "SHA256SUMS.txt").write_text(
        f"{hashlib.sha256(payload).hexdigest()}  {ASSET}\n", encoding="utf-8"
    )
    identity = "https://github.com/OpenTechIL/agentry/.github/workflows/release-binaries.yml"
    workflow = "ci.yml" if failure == "wrong-signer" else "release-binaries.yml"
    tag = "v1.2.2" if failure == "wrong-tag" else "v1.2.3"
    issuer = (
        "https://example.com"
        if failure == "wrong-issuer"
        else "https://token.actions.githubusercontent.com"
    )
    (tmp_path / "SHA256SUMS.txt.cosign.bundle").write_text(
        f"{identity.replace('release-binaries.yml', workflow)}@refs/tags/{tag}\n{issuer}\n",
        encoding="utf-8",
    )
    stubs = {
        "uname": 'case "$1" in -s) echo Linux ;; -m) echo x86_64 ;; esac',
        "curl": """set -eu
file="${2##*/}"
printf '%s\\n' "$file" >> "$FIXTURES/downloads"
[ "$FAILURE:$file" != "missing-bundle:SHA256SUMS.txt.cosign.bundle" ]
cp "$FIXTURES/$file" "$4"
if [ "$FAILURE:$file" = "tampered:SHA256SUMS.txt" ] ||
   [ "$FAILURE:$file" = "wrong-asset:agentry-1.2.3-linux-x86_64" ]; then
    printf 'tampered\\n' >> "$4"
fi
""",
        "cosign": """set -eu
[ "$1" = verify-blob ]
[ "$2" = --bundle ] && [ -f "$3" ]
[ "$4" = --certificate-identity ]
[ "$5" = "https://github.com/OpenTechIL/agentry/.github/workflows/release-binaries.yml@refs/tags/v1.2.3" ]
[ "$6" = --certificate-oidc-issuer ] && [ "$7" = https://token.actions.githubusercontent.com ]
touch "$FIXTURES/verified"
[ "$(sed -n '1p' "$3")" = "$5" ]
[ "$(sed -n '2p' "$3")" = "$7" ]
cmp "$8" "$FIXTURES/SHA256SUMS.txt"
""",
    }
    for name, script in stubs.items():
        executable = tools / name
        executable.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
        executable.chmod(0o755)

    install_dir = tmp_path / "install"
    result = subprocess.run(
        ["sh", str(INSTALLER)],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "FIXTURES": str(tmp_path),
            "FAILURE": failure,
            "AGENTRY_VERSION": "1.2.3",
            "AGENTRY_INSTALL_DIR": str(install_dir),
            "AGENTRY_LIB_DIR": str(tmp_path / "lib"),
        },
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    downloads = (tmp_path / "downloads").read_text(encoding="utf-8").splitlines()
    assert downloads[:2] == ["SHA256SUMS.txt", "SHA256SUMS.txt.cosign.bundle"]
    assert (tmp_path / "verified").exists() == (failure != "missing-bundle")
    if failure:
        assert result.returncode != 0
        assert not install_dir.exists()
        assert downloads[2:] == ([ASSET] if failure == "wrong-asset" else [])
    else:
        assert result.returncode == 0, result.stderr
        assert downloads[2:] == [ASSET]
        assert (install_dir / "agentry").read_bytes() == payload
