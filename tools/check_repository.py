"""Check the small publication boundary for consistency and stale material."""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TEXT_SUFFIXES = {".cff", ".json", ".md", ".mjs", ".py", ".toml", ".txt", ""}


def main() -> None:
    files = sorted(
        path
        for path in ROOT.rglob("*")
        if path.is_file()
        and not {"__pycache__", "node_modules", ".venv", "build", "dist"}.intersection(path.parts)
        and ".git" not in path.parts
        and path.suffix in TEXT_SUFFIXES
    )
    for path in files:
        if path.suffix == ".json":
            json.loads(path.read_text(encoding="utf-8"))

    lock = json.loads((ROOT / "validation" / "PROTOCOL-LOCK.json").read_text())
    protocol = ROOT / "validation" / lock["file"]
    digest = hashlib.sha256(protocol.read_bytes()).hexdigest()
    if digest != lock["sha256"]:
        raise SystemExit("validation protocol commitment mismatch")

    link_pattern = re.compile(r"(?<!!)\[[^]]+\]\(([^)]+)\)")
    for path in (p for p in files if p.suffix == ".md"):
        for target in link_pattern.findall(path.read_text(encoding="utf-8")):
            if "://" in target or target.startswith("#") or target.startswith("mailto:"):
                continue
            clean = target.split("#", 1)[0]
            if clean and not (path.parent / clean).exists():
                raise SystemExit(f"broken internal link {target!r} in {path.name}")

    package = json.loads((ROOT / "package.json").read_text())
    if package.get("author") != "blackscaletech":
        raise SystemExit("unexpected JavaScript author")
    if (ROOT / ".github" / "CODEOWNERS").read_text().strip() != "* @blackscaletech":
        raise SystemExit("unexpected code owner")
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    citation = (ROOT / "CITATION.cff").read_text()
    if pyproject["authors"] != [{"name": "blackscaletech"}]:
        raise SystemExit("unexpected Python author")
    if "  - name: blackscaletech" not in citation:
        raise SystemExit("unexpected citation author")

    version = (ROOT / "VERSION").read_text().strip()
    if package["version"] != version or f"version: {version}\n" not in citation:
        raise SystemExit("package version mismatch")
    if pyproject["version"] != version.replace("-alpha.", "a"):
        raise SystemExit("Python version mismatch")

    print(f"repository audit passed: {len(files)} text files")


if __name__ == "__main__":
    main()
