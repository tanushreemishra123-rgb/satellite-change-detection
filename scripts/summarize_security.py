"""Print deterministic, Topcoder-style summaries for security scan JSON files."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any


SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN")


def score(count: int) -> int:
    """Apply the published 0-to-5 threshold used by the security scorecard."""
    if count >= 10:
        return 0
    if count >= 5:
        return 1
    if count >= 3:
        return 2
    if count == 2:
        return 3
    if count == 1:
        return 4
    return 5


def load_report(path: str) -> dict[str, Any]:
    report = Path(path)
    if not report.is_file():
        raise SystemExit(f"Security report was not created: {report}")
    return json.loads(report.read_text(encoding="utf-8"))


def sast_summary(label: str, report: dict[str, Any]) -> None:
    counts = Counter()
    for finding in report.get("results", []):
        extra = finding.get("extra") or {}
        severity = str(extra.get("severity") or finding.get("severity") or "WARNING").upper()
        counts[severity] += 1

    errors = counts["ERROR"]
    warnings = counts["WARNING"]
    print(f"================ {label} scorecard summary ================")
    print(f"ERROR   count: {errors}  (scorecard 1.1.1 — target 0)")
    print(f"WARNING count: {warnings}  (scorecard 1.1.2 — target 0)")
    print("-----------------------------------------------------------")
    if errors == 0 and warnings == 0:
        print("CLEAN: 0 ERROR / 0 WARNING — scorecard 100.")
    else:
        print("Review the uploaded JSON artifact for rule IDs and file locations.")


def blank_counts() -> Counter[str]:
    return Counter({severity: 0 for severity in SEVERITIES})


def trivy_summary(report: dict[str, Any]) -> None:
    categories = {
        "Vulnerabilities": blank_counts(),
        "Misconfigurations": blank_counts(),
        "Secrets": blank_counts(),
        "Licenses": blank_counts(),
    }
    for result in report.get("Results", []):
        for field, counts in categories.items():
            for finding in result.get(field) or []:
                severity = str(finding.get("Severity") or "UNKNOWN").upper()
                counts[severity if severity in SEVERITIES else "UNKNOWN"] += 1

    def as_json(counts: Counter[str]) -> str:
        return json.dumps({severity: counts[severity] for severity in SEVERITIES}, separators=(",", ":"))

    vulnerabilities = categories["Vulnerabilities"]
    misconfigurations = categories["Misconfigurations"]
    secrets = categories["Secrets"]
    licenses = categories["Licenses"]
    other_vulnerabilities = vulnerabilities["MEDIUM"] + vulnerabilities["LOW"] + vulnerabilities["UNKNOWN"]
    license_critical_high = licenses["CRITICAL"] + licenses["HIGH"]

    print("================ Trivy summary ================")
    print(f"Vulnerabilities (CVE): {as_json(vulnerabilities)}")
    print(f"Misconfigurations (IaC): {as_json(misconfigurations)}")
    print(f"Secrets: {as_json(secrets)}")
    print(f"Licenses: {as_json(licenses)}")
    print()
    print("================ Scorecard counts / scores ================")
    print(f"Vulnerability CRITICAL: {vulnerabilities['CRITICAL']} → {score(vulnerabilities['CRITICAL'])}/5")
    print(f"Vulnerability HIGH: {vulnerabilities['HIGH']} → {score(vulnerabilities['HIGH'])}/5")
    print(f"Vulnerability other: {other_vulnerabilities} → {score(other_vulnerabilities)}/5")
    print(f"Misconfiguration CRITICAL: {misconfigurations['CRITICAL']} → {score(misconfigurations['CRITICAL'])}/5")
    print(f"Misconfiguration HIGH: {misconfigurations['HIGH']} → {score(misconfigurations['HIGH'])}/5")
    print(f"Secret CRITICAL: {secrets['CRITICAL']} → {score(secrets['CRITICAL'])}/5")
    print(f"Secret HIGH: {secrets['HIGH']} → {score(secrets['HIGH'])}/5")
    print(f"License CRITICAL+HIGH: {license_critical_high} → {score(license_critical_high)}/5")
    if all(counts[severity] == 0 for counts in categories.values() for severity in ("CRITICAL", "HIGH")):
        print()
        print("No CRITICAL/HIGH findings.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=("sast", "trivy"))
    parser.add_argument("report")
    parser.add_argument("--label", default="SAST")
    args = parser.parse_args()
    report = load_report(args.report)
    if args.kind == "sast":
        sast_summary(args.label, report)
    else:
        trivy_summary(report)


if __name__ == "__main__":
    main()
