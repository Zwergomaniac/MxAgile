#!/usr/bin/env python3
"""Run every check of the extension and report each suite as PASS, FAIL or UNAVAILABLE.

UNAVAILABLE (a missing tool) is never reported as PASS. Two MxMocketeer product tests
check MxAgile Core files the extension does not carry; they are deselected here and listed
as NOT RUN, so they stay visible instead of silently disappearing.

  python3 tests/run.py
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRODUCT = ROOT / "products/MxMocketeer"
CORE_COUPLED = {
    "MocketeerSkillTests::test_framework_keeps_only_canonical_mocketeer_sources":
        "checks MxAgile Core's platform projections and generator script",
    "FunctionalContractTests::test_debt_generates_existing_tc_schema_candidates_without_html_authority":
        "reads MxAgile Core's .mxagile/skills/verification-plan.md",
}


def suite(name: str, command: list[str], cwd: Path = ROOT) -> tuple[str, str]:
    env = dict(os.environ, POWERSHELL_TELEMETRY_OPTOUT="1", PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, env=env)
    output = (result.stdout + result.stderr).strip().splitlines()
    summary = next((line.strip() for line in reversed(output) if "PASS" in line or "passed" in line or line.startswith("OK")), output[-1] if output else "")
    return ("PASS" if result.returncode == 0 else "FAIL"), summary


def main() -> int:
    results: list[tuple[str, str, str]] = []
    for name in ("check_extension.py", "test_mocketeer_extract.py", "test_vendor_into_brain.py", "test_harness_adapters.py",
                 "test_parity.py", "test_concord_launcher.py", "test_mocketeer_compare.py"):
        results.append((name, *suite(name, [sys.executable, "-I", f"tests/{name}"])))

    missing = [m for m in ("pytest", "yaml", "jsonschema") if importlib.util.find_spec(m) is None]
    if missing:
        results.append(("MxMocketeer test_mocketeer_skills.py", "UNAVAILABLE", f"missing Python modules: {', '.join(missing)}"))
    else:
        deselect = [arg for test in CORE_COUPLED for arg in ("--deselect", f"tests/test_mocketeer_skills.py::{test}")]
        results.append(("MxMocketeer test_mocketeer_skills.py",
                        *suite("product", [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                                           "tests/test_mocketeer_skills.py", *deselect], cwd=PRODUCT)))
    pwsh = shutil.which("pwsh")
    for script in ("tests/test-mocketeer-validation.ps1", "tests/test-transformations.ps1"):
        label = f"MxMocketeer {Path(script).name}"
        if pwsh is None:
            results.append((label, "UNAVAILABLE", "pwsh not installed"))
        else:
            results.append((label, *suite(label, [pwsh, "-NoProfile", "-File", script], cwd=PRODUCT)))
    label = "test-transformation-behavioral.ps1 (Phase 6 executor)"
    if pwsh is None:
        results.append((label, "UNAVAILABLE", "pwsh not installed"))
    else:
        results.append((label, *suite(label, [pwsh, "-NoProfile", "-File", "tests/test-transformation-behavioral.ps1"])))

    width = max(len(name) for name, _, _ in results)
    for name, status, detail in results:
        print(f"{status:<12} {name:<{width}}  {detail}")
    for test, reason in CORE_COUPLED.items():
        print(f"{'NOT RUN':<12} {test.split('::')[1]}  (MxAgile Core only: {reason})")
    return 0 if all(status == "PASS" for _, status, _ in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
