"""Extend uv's release SBOM with isolated build pins and evaluate Grype findings."""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path


def add_build_dependencies(sbom: dict, lock: dict) -> dict:
    components = sbom["components"]
    seen = {component["purl"] for component in components}
    constraints = lock["manifest"]["build-constraints"]
    if not components or not constraints:
        raise ValueError("dependency inventory is incomplete")
    for constraint in constraints:
        name = constraint["name"]
        specifier = constraint["specifier"]
        if not specifier.startswith("==") or "*" in specifier or not constraint["hashes"]:
            raise ValueError(f"expected an exact hashed build pin for {name}")
        version = specifier.removeprefix("==")
        purl = f"pkg:pypi/{name}@{version}"
        if purl not in seen:
            components.append(
                {"type": "library", "name": name, "version": version, "purl": purl, "bom-ref": purl}
            )
            seen.add(purl)
    return sbom


def evaluate(report: dict, exceptions: list[dict], today: date) -> int:
    active = {}
    for entry in exceptions:
        key = (entry["id"], entry["package"], entry["version"])
        if not all((*key, entry["owner"].strip(), entry["reason"].strip())):
            raise ValueError(
                "exception requires an advisory, exact package version, owner and reason"
            )
        if today <= date.fromisoformat(entry["expires"]):
            active[key] = entry

    blocked = 0
    matches = report["matches"]
    if not isinstance(matches, list):
        raise ValueError("invalid match list in Grype report")
    for match in matches:
        vulnerability = match["vulnerability"]
        package = match["artifact"]
        advisory = vulnerability["id"]
        severity = vulnerability["severity"].lower()
        fixes = vulnerability["fix"]["versions"]
        actionable = (
            severity in {"high", "critical"} and vulnerability["fix"]["state"] == "fixed" and fixes
        )
        key = (advisory, package["name"], package["version"])
        status = "reported"
        if actionable and key in active:
            status = f"excepted until {active[key]['expires']}"
        elif actionable:
            status = "blocks release"
            blocked += 1
        fixed_in = ", ".join(fixes) or "no published fix"
        print(f"{advisory} {key[1]} {key[2]} {severity} ({fixed_in}) [{status}]")
    print(f"Dependency scan found {len(matches)} matches and {blocked} blocking findings.")
    return int(blocked > 0)


def main() -> int:
    command, filename = sys.argv[1:]
    data = json.loads(Path(filename).read_text(encoding="utf-8"))
    if command == "inventory":
        import tomllib

        lock = tomllib.loads(Path("uv.lock").read_text(encoding="utf-8"))
        print(json.dumps(add_build_dependencies(data, lock)))
        return 0
    if command == "gate":
        exceptions = json.loads(Path(".github/dependency-scan-exceptions.json").read_text("utf-8"))
        return evaluate(data, exceptions, datetime.now(timezone.utc).date())
    raise ValueError(f"unknown command {command}")


if __name__ == "__main__":
    raise SystemExit(main())
