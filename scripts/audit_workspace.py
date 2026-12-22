"""Read-only workspace audit. Standard library only.

Writes one report file. Never prints secret values or dataset records.
Usage (from the project root): python scripts/audit_workspace.py
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

SKIP_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "dist",
    "build",
    ".pytest_cache",
}
EXPECTED_KEYS = [
    "GEMINI_API_KEY",
    "JWT_SECRET",
    "MYSQL_HOST",
    "MYSQL_PORT",
    "MYSQL_USER",
    "MYSQL_PASSWORD",
    "MYSQL_DATABASE",
]


def run(command: list[str], cwd: Path) -> str:
    executable = shutil.which(command[0])
    if executable is None:
        return "not found on PATH"
    try:
        result = subprocess.run(
            [executable, *command[1:]],
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return f"failed: {type(error).__name__}"
    return (result.stdout or result.stderr).strip() or "(no output)"


def list_files(root: Path) -> list[str]:
    found = []
    for path in root.rglob("*"):
        relative = path.relative_to(root)
        if path.is_file() and not SKIP_DIRS.intersection(relative.parts):
            found.append(relative.as_posix())
    return sorted(found)


def env_status(env_file: Path) -> dict[str, str]:
    """Report set / empty / missing for expected keys only. Values are never returned."""
    status = dict.fromkeys(EXPECTED_KEYS, "missing")
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            name, separator, value = line.strip().removeprefix("export ").partition("=")
            name = name.strip()
            if separator and name in status:
                status[name] = "set" if value.strip().strip("\"'") else "empty"
    return status


def describe(path: Path) -> str:
    """Summarise structure (counts and field names) without copying records."""
    suffix = path.suffix.lower()
    try:
        if suffix == ".csv":
            with path.open(encoding="utf-8-sig", newline="") as handle:
                reader = csv.reader(handle)
                header = next(reader, [])
                rows = sum(1 for row in reader if row)
            return f"rows={rows}; columns={header}"
        if suffix == ".json":
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(data, list):
                keys = sorted({k for item in data if isinstance(item, dict) for k in item})
                return f"items={len(data)}; keys={keys}"
            if isinstance(data, dict):
                return "; ".join(
                    f"{k}: {len(v)} entries" if isinstance(v, (list, dict)) else f"{k}: scalar"
                    for k, v in data.items()
                )
            return "scalar JSON"
        if suffix == ".jsonl":
            lines = path.read_text(encoding="utf-8-sig").splitlines()
            return f"items={sum(1 for line in lines if line.strip())}"
    except (ValueError, csv.Error, OSError) as error:
        return f"could not parse: {type(error).__name__}"
    return "not parsed"


def build_report(root: Path) -> str:
    out = ["# Workspace Audit Report", "", "## Tool versions"]
    commands = {
        "Python": [sys.executable, "--version"],
        "Node.js": ["node", "--version"],
        "npm": ["npm", "--version"],
        "MySQL client": ["mysql", "--version"],
        "Docker": ["docker", "--version"],
        "Docker Compose": ["docker", "compose", "version"],
    }
    out += [f"- {name}: {run(command, root)}" for name, command in commands.items()]

    out += ["", "## Git status", "```", run(["git", "status", "--short", "--branch"], root), "```"]

    files = list_files(root)
    out += ["", f"## Files ({len(files)})", "```", *files[:400], "```"]
    if len(files) > 400:
        out.append(f"({len(files) - 400} more not listed)")

    out += ["", "## Environment (.env values are never shown)"]
    out += [f"- {key}: {state}" for key, state in env_status(root / ".env").items()]

    official = root / "data" / "official"
    data_files = sorted(p for p in official.rglob("*") if p.is_file()) if official.is_dir() else []
    out += ["", f"## data/official ({len(data_files)} files; 6 expected)"]
    for path in data_files:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        out += [
            f"### {path.relative_to(official).as_posix()}",
            f"- bytes: {path.stat().st_size}",
            f"- sha256: {digest}",
            f"- {describe(path)}",
        ]

    for path in data_files:
        if path.name.lower().startswith("readme"):
            out += [
                "",
                f"## Dataset README: {path.name}",
                "````",
                path.read_text(encoding="utf-8-sig", errors="replace"),
                "````",
            ]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    root = args.root.resolve()
    target = root / "docs" / "AUDIT_REPORT.md"
    if target.exists():
        print(f"{target} already exists. Rename it first; nothing was overwritten.")
        return 1
    report = build_report(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(report, encoding="utf-8")
    print(f"Wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
