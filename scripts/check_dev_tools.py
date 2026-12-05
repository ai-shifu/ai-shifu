#!/usr/bin/env python3
"""Doctor for the local lefthook toolchain.

The repository runs its pre-commit / commit-msg checks through lefthook. Those
git hooks only fire after ``lefthook install`` has wired them into
``.git/hooks``, and even then each hook shells out to tools that must already be
on ``PATH`` or installed in the matching npm package. These include Ruff,
Commitizen, the pre-commit-hooks console scripts, Web Prettier, and the frontend
wording checker packages. If lefthook or a dependency is missing, local checks
are silently skipped or fail with a cryptic ``command not found``.
The repository harness also needs markdown-it-py in the current Python environment.

Run this from the repository root before committing to find what is missing and
exactly how to install it::

    python scripts/check_dev_tools.py

Exit status:
    0  every required tool is present (Web frontend gaps are warnings by default)
    1  a required tool, or the installed git hook, is missing

Pass ``--strict`` to also fail when Web frontend tooling is missing.

NOTE: the pinned versions in the install hints below mirror ``lefthook.yml``'s
header (the single source of truth). Keep them in sync when a tool is bumped
there.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from importlib import import_module
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Install hints. Versions mirror lefthook.yml's header comment (lines 10-13).
if sys.platform == "darwin":
    LEFTHOOK_PKG_INSTALL = "brew install lefthook"
else:
    LEFTHOOK_PKG_INSTALL = (
        "npm install -g @evilmartians/lefthook  # (or use your package manager)"
    )
PIP_INSTALL = (
    "python -m pip install ruff==0.17.6 commitizen==4.19.4 "
    "pre-commit-hooks==6.0.0 markdown-it-py==4.3.0"
)
RUFF_VERSION = "0.17.6"
MARKDOWN_IT_VERSION = "4.3.0"
NPM_INSTALL = "cd src/web && npm ci"
LABEL_CHECKER_INSTALL = "npm ci --prefix scripts/frontend-label-check --ignore-scripts"
LEFTHOOK_INSTALL = "lefthook install"
NODE_INSTALL = "install Node.js (see INSTALL_MANUAL.md for the supported version)"

# Console scripts provided by the pre-commit-hooks pip package and invoked by
# lefthook.yml's pre-commit hook.
PRE_COMMIT_HOOKS_SCRIPTS = (
    "check-yaml",
    "check-json",
    "check-merge-conflict",
    "check-symlinks",
    "end-of-file-fixer",
    "trailing-whitespace-fixer",
    "pretty-format-json",
    "requirements-txt-fixer",
)

# Web frontend prettier is installed locally, not on PATH (see lefthook.yml).
WEB_PRETTIER = ROOT / "src" / "web" / "node_modules" / ".bin" / "prettier"
LABEL_CHECKER_MODULES = ROOT / "scripts" / "frontend-label-check" / "node_modules"


class Check:
    """A single tool/state check and the command that fixes it."""

    def __init__(self, name: str, ok: bool, fix: str, *, required: bool = True) -> None:
        """Record a development-tool availability check."""
        self.name = name
        self.ok = ok
        self.fix = fix
        self.required = required


def _hooks_dir() -> Path | None:
    """Return the directory git uses for hooks, honoring core.hooksPath."""
    try:
        configured = subprocess.run(
            ["git", "config", "--get", "core.hooksPath"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if configured.returncode == 0 and configured.stdout.strip():
            # git config values may use ~ / ~user; Path() does not expand it.
            path = Path(configured.stdout.strip()).expanduser()
            return path if path.is_absolute() else (ROOT / path)

        resolved = subprocess.run(
            ["git", "rev-parse", "--git-path", "hooks"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        path = Path(resolved.stdout.strip())
        return path if path.is_absolute() else (ROOT / path)
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def _lefthook_hook_installed() -> bool:
    """Report whether ``lefthook install`` has wired the pre-commit hook in."""
    hooks_dir = _hooks_dir()
    if hooks_dir is None:
        return False
    pre_commit = hooks_dir / "pre-commit"
    if not pre_commit.is_file():
        return False
    try:
        return "lefthook" in pre_commit.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False


def _ruff_version_matches() -> bool:
    """Report whether the Ruff binary on PATH matches the repository pin."""
    ruff = shutil.which("ruff")
    if ruff is None:
        return False
    try:
        result = subprocess.run(
            [ruff, "--version"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
    except (subprocess.CalledProcessError, OSError):
        return False
    return result.stdout.strip() == f"ruff {RUFF_VERSION}"


def _markdown_it_version_matches() -> bool:
    """Report whether this Python environment can load the pinned parser."""
    try:
        return import_module("markdown_it").__version__ == MARKDOWN_IT_VERSION
    except ImportError:
        return False


def collect_checks() -> tuple[list[Check], list[Check]]:
    """Return (core_checks, frontend_checks)."""
    lefthook_present = shutil.which("lefthook") is not None

    core: list[Check] = [
        Check("lefthook", lefthook_present, LEFTHOOK_PKG_INSTALL),
        # Only meaningful once the binary exists; surface the install step
        # regardless so a half-finished setup is obvious.
        Check(
            "lefthook git hooks (lefthook install)",
            lefthook_present and _lefthook_hook_installed(),
            LEFTHOOK_INSTALL,
        ),
        Check(f"ruff {RUFF_VERSION}", _ruff_version_matches(), PIP_INSTALL),
        Check(
            f"markdown-it-py {MARKDOWN_IT_VERSION}",
            _markdown_it_version_matches(),
            PIP_INSTALL,
        ),
        Check("cz (commitizen)", shutil.which("cz") is not None, PIP_INSTALL),
    ]
    core.extend(
        Check(script, shutil.which(script) is not None, PIP_INSTALL)
        for script in PRE_COMMIT_HOOKS_SCRIPTS
    )

    frontend: list[Check] = [
        Check("node", shutil.which("node") is not None, NODE_INSTALL, required=False),
        Check("npm", shutil.which("npm") is not None, NODE_INSTALL, required=False),
        Check(
            "Web frontend prettier (node_modules)",
            WEB_PRETTIER.is_file(),
            NPM_INSTALL,
            required=False,
        ),
        Check(
            "frontend wording checker (typescript, parse5)",
            all(
                (LABEL_CHECKER_MODULES / package / "package.json").is_file()
                for package in ("typescript", "parse5")
            ),
            LABEL_CHECKER_INSTALL,
            required=False,
        ),
    ]
    return core, frontend


def _report(title: str, checks: list[Check]) -> None:
    print(title)
    for check in checks:
        mark = "OK  " if check.ok else "MISS"
        print(f"  [{mark}] {check.name}")


def _fix_lines(missing: list[Check]) -> list[str]:
    """Collect unique fix commands, preserving first-seen order."""
    seen: list[str] = []
    for check in missing:
        if check.fix not in seen:
            seen.append(check.fix)
    return seen


def main() -> int:
    """Verify lefthook and every required developer tool."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="treat missing Web frontend tooling as a failure too",
    )
    args = parser.parse_args()

    core, frontend = collect_checks()

    _report("Core lefthook toolchain:", core)
    print()
    _report("Web frontend toolchain:", frontend)
    print()

    missing_core = [c for c in core if not c.ok]
    missing_frontend = [c for c in frontend if not c.ok]

    if missing_core:
        print("Missing required tooling. Install with:")
        for line in _fix_lines(missing_core):
            print(f"  {line}")
        print()

    if missing_frontend:
        label = (
            "Missing Web frontend tooling"
            if args.strict
            else (
                "Web frontend tooling missing (warning; needed before committing "
                "frontend changes)"
            )
        )
        print(f"{label}. Install with:")
        for line in _fix_lines(missing_frontend):
            print(f"  {line}")
        print()

    failed = bool(missing_core) or (bool(missing_frontend) and args.strict)
    if failed:
        print("Dev tooling check FAILED. See the commands above.")
        return 1

    if missing_frontend:
        print("Core tooling OK (Web frontend gaps reported as warnings).")
    else:
        print("All dev tooling present. Local lefthook checks will run.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
