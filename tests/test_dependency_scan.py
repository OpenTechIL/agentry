from datetime import date

import pytest
from scripts.dependency_scan import add_build_dependencies, evaluate

TODAY = date(2026, 12, 15)


def test_inventory_includes_isolated_and_packaging_versions():
    sbom = {"components": [{"purl": "pkg:pypi/packaging@25.0"}]}
    lock = {
        "manifest": {
            "build-constraints": [
                {"name": "packaging", "specifier": "==26.4", "hashes": ["fixture"]},
                {"name": "hatchling", "specifier": "==1.33.0", "hashes": ["fixture"]},
            ]
        }
    }
    assert {item["purl"] for item in add_build_dependencies(sbom, lock)["components"]} == {
        "pkg:pypi/packaging@25.0",
        "pkg:pypi/packaging@26.4",
        "pkg:pypi/hatchling@1.33.0",
    }


@pytest.mark.parametrize(
    ("severity", "fixes", "expiry", "exception_version", "blocked"),
    [
        ("High", ["2.0"], None, "1.0", 1),
        ("Critical", ["2.0"], None, "1.0", 1),
        ("Medium", ["2.0"], None, "1.0", 0),
        ("Critical", [], None, "1.0", 0),
        ("High", ["2.0"], "2026-12-15", "1.0", 0),
        ("High", ["2.0"], "2026-12-14", "1.0", 1),
        ("High", ["2.0"], "2026-12-16", "1.1", 1),
    ],
)
def test_gate_blocks_actionable_findings_without_a_current_exact_exception(
    severity, fixes, expiry, exception_version, blocked
):
    report = {
        "matches": [
            {
                "artifact": {"name": "example", "version": "1.0"},
                "vulnerability": {
                    "id": "GHSA-fixture",
                    "severity": severity,
                    "fix": {"state": "fixed" if fixes else "not-fixed", "versions": fixes},
                },
            }
        ]
    }
    exceptions = (
        [
            {
                "id": "GHSA-fixture",
                "package": "example",
                "version": exception_version,
                "expires": expiry,
                "owner": "maintainer",
                "reason": "reviewed mitigation",
            }
        ]
        if expiry
        else []
    )
    assert evaluate(report, exceptions, TODAY) == blocked


def test_missing_report_results_fail_closed():
    with pytest.raises(KeyError):
        evaluate({}, [], TODAY)


def test_malformed_report_results_fail_closed():
    with pytest.raises(ValueError, match="invalid match list"):
        evaluate({"matches": {}}, [], TODAY)
