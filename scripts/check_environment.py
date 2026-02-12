#!/usr/bin/env python3
"""
CI Environment Checker

Validates the CI environment is correctly configured for Cypress test execution.
Checks for Node.js, npm, Cypress binary, environment variables, and browser
availability.

Usage:
    python scripts/check_environment.py
    python scripts/check_environment.py --verbose
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config.environment import CIEnvironment
from src.install.cache import BinaryCache


def check_command(name: str, version_flag: str = "--version") -> tuple:
    """Check if a command is available and get its version.

    Returns:
        Tuple of (available: bool, version: str).
    """
    path = shutil.which(name)
    if not path:
        return False, ""

    try:
        result = subprocess.run(
            [name, version_flag],
            capture_output=True,
            text=True,
            timeout=10,
        )
        version = result.stdout.strip() or result.stderr.strip()
        return True, version
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return True, "unknown"


def main() -> int:
    parser = argparse.ArgumentParser(description="Check CI environment for Cypress")
    parser.add_argument("--verbose", "-v", action="store_true", help="Show detailed output")
    args = parser.parse_args()

    print("Cypress CI Environment Check")
    print("=" * 50)

    issues = []
    warnings = []

    # Check Node.js
    node_ok, node_version = check_command("node")
    if node_ok:
        print(f"  [OK] Node.js: {node_version}")
    else:
        print("  [FAIL] Node.js: not found")
        issues.append("Node.js is required but not found in PATH")

    # Check npm
    npm_ok, npm_version = check_command("npm")
    if npm_ok:
        print(f"  [OK] npm: {npm_version}")
    else:
        print("  [FAIL] npm: not found")
        issues.append("npm is required but not found in PATH")

    # Check npx
    npx_ok, npx_version = check_command("npx")
    if npx_ok:
        print(f"  [OK] npx: {npx_version}")
    else:
        print("  [WARN] npx: not found")
        warnings.append("npx not found; some features may not work")

    # Check Cypress binary cache
    cache = BinaryCache()
    versions = cache.list_versions()
    if versions:
        print(f"  [OK] Cypress cache: {len(versions)} version(s) cached")
        if args.verbose:
            for v in versions:
                print(f"       - {v}")
    else:
        print("  [INFO] Cypress cache: no cached versions")

    # Check CI environment
    ci_env = CIEnvironment()
    print()
    print("CI Environment:")
    print(f"  CI detected: {'yes' if ci_env.is_ci else 'no'}")
    print(f"  Provider: {ci_env.provider.value}")
    print(f"  Record key: {'set' if ci_env.record_key else 'not set'}")
    print(f"  CI build ID: {ci_env.ci_build_id or 'not set'}")
    print(f"  Branch: {ci_env.branch or 'unknown'}")
    print(f"  Commit: {ci_env.commit_sha[:8] if ci_env.commit_sha else 'unknown'}")

    env_issues = ci_env.validate()
    for issue in env_issues:
        if issue.startswith("WARNING"):
            warnings.append(issue)
        else:
            print(f"  {issue}")

    # Check Xvfb on Linux
    if sys.platform == "linux":
        xvfb_ok, _ = check_command("Xvfb", "-help")
        display = os.environ.get("DISPLAY")
        print()
        print("Display:")
        if display:
            print(f"  [OK] DISPLAY={display}")
        elif xvfb_ok:
            print("  [OK] Xvfb available (will use virtual display)")
        else:
            print("  [WARN] No DISPLAY and no Xvfb; headless execution may fail")
            warnings.append("No DISPLAY or Xvfb on Linux")

    # Check Cypress-relevant env vars
    if args.verbose:
        cypress_vars = {
            k: v for k, v in os.environ.items() if k.startswith("CYPRESS_")
        }
        if cypress_vars:
            print()
            print("Cypress Environment Variables:")
            for k, v in sorted(cypress_vars.items()):
                if "KEY" in k or "SECRET" in k or "TOKEN" in k:
                    print(f"  {k}=****")
                else:
                    print(f"  {k}={v}")

    # Summary
    print()
    print("=" * 50)
    if issues:
        print(f"ERRORS ({len(issues)}):")
        for issue in issues:
            print(f"  - {issue}")
        return 1
    elif warnings:
        print(f"OK with {len(warnings)} warning(s)")
        for w in warnings:
            print(f"  - {w}")
        return 0
    else:
        print("All checks passed!")
        return 0


if __name__ == "__main__":
    sys.exit(main())
