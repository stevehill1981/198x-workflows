#!/usr/bin/env python3
"""Give crates built on a breaking release a breaking version of their own.

When a crate's only change is that a crate it depends on was released,
release-plz gives it the next patch version, even if that dependency's new
version is a breaking one. If the crate exposes the dependency's types, the
patch is not compatible: cargo hands it to projects that still hold the old
dependency, they end up with two versions of those types, and they stop
compiling. It happened to emu198x-runtime-commodore-c64 0.54.0.

This compares the release branch with its base. A published library whose
normal dependency inside the workspace moved to an incompatible version, and
which moved only to a compatible one itself, goes to its next breaking
version. That can make its own dependents incompatible, so it repeats until
nothing changes. It can't tell whether a dependency's types are exposed, so it
assumes they are: a breaking number nobody needed costs less than a build that
fails.

For each crate it rewrites the version, the requirements on it inside the
workspace, its entries in tracked lockfiles and its new changelog entry.

Not covered: a crate that inherits the workspace's version (reported as a
warning, because raising it would raise every crate that shares the number);
a version raised by hand on the base before the release; and dependencies in
other repositories, where the commit that takes the new version has to be
marked breaking.
"""

from __future__ import annotations

import json
import re
import subprocess
import tomllib
from pathlib import Path

_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:\+.*)?$")
_ENTRY = re.compile(r"^## \[\d")
_UPDATED = "updated the following local packages:"
BREAKING = "[**breaking**] "


class Problem(Exception):
    """The release branch can't be corrected safely."""


def run(*args: str) -> str:
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def parts(version: str) -> tuple[int, int, int] | None:
    """The version's numbers, or nothing for a pre-release."""
    found = _VERSION.match(version)
    return tuple(int(n) for n in found.groups()) if found else None


def compatible_range(version: tuple[int, int, int]) -> tuple[int, ...]:
    """What cargo holds fixed: versions that share it are interchangeable."""
    major, minor, patch = version
    if major:
        return (major,)
    return (0, minor) if minor else (0, 0, patch)


def is_breaking(old: str, new: str) -> bool:
    before, after = parts(old), parts(new)
    if before is None or after is None:
        return False
    return compatible_range(before) != compatible_range(after)


def next_breaking(version: str) -> str:
    major, minor, patch = parts(version)
    if major:
        return f"{major + 1}.0.0"
    return f"0.{minor + 1}.0" if minor else f"0.0.{patch + 1}"


def workspace() -> tuple[Path, dict[str, dict]]:
    data = json.loads(run("cargo", "metadata", "--no-deps", "--format-version", "1"))
    return Path(data["workspace_root"]), {p["name"]: p for p in data["packages"]}


def local_dependencies(package: dict, names: dict[str, dict]) -> list[str]:
    """Workspace crates a package's own code is built on. Development and
    build dependencies can't appear in its public types."""
    return sorted(
        {
            d["name"]
            for d in package["dependencies"]
            if d["kind"] is None and d.get("path") and d["name"] in names
        }
    )


def is_published_library(package: dict) -> bool:
    kinds = {kind for target in package["targets"] for kind in target["kind"]}
    return package["publish"] != [] and bool(kinds & {"lib", "rlib", "proc-macro"})


def base_manifest(base: str, path: Path) -> dict:
    try:
        return tomllib.loads(run("git", "show", f"{base}:{path.as_posix()}"))
    except subprocess.CalledProcessError:
        return {}


def base_versions(base: str, root: Path, packages: dict[str, dict]) -> dict[str, str]:
    """Each crate's version on the base; a crate that is new has none."""
    shared = base_manifest(base, Path("Cargo.toml")).get("workspace", {})
    found = {}
    for name, package in packages.items():
        path = Path(package["manifest_path"]).relative_to(root)
        version = base_manifest(base, path).get("package", {}).get("version")
        if isinstance(version, dict):
            version = shared.get("package", {}).get("version")
        if version:
            found[name] = version
    return found


def inherits_version(package: dict) -> bool:
    manifest = tomllib.loads(Path(package["manifest_path"]).read_text(encoding="utf-8"))
    return isinstance(manifest["package"].get("version"), dict)


def plan(
    packages: dict[str, dict], before: dict[str, str]
) -> tuple[dict[str, str], dict[str, list[str]], list[str]]:
    """The versions to raise, the breaking dependencies behind each, and the
    crates that need raising but share the workspace's version."""
    now = {name: package["version"] for name, package in packages.items()}
    raised: dict[str, str] = {}
    shared: list[str] = []

    def broken(name: str) -> bool:
        return name in before and is_breaking(before[name], now[name])

    changed = True
    while changed:
        changed = False
        for name, package in sorted(packages.items()):
            if name in shared or name not in before or broken(name):
                continue
            if not is_published_library(package) or parts(before[name]) is None:
                continue
            # Not in this release, so nothing is published against the new
            # dependency.
            if now[name] == before[name]:
                continue
            if not any(broken(d) for d in local_dependencies(package, packages)):
                continue
            if inherits_version(package):
                shared.append(name)
                continue
            now[name] = raised[name] = next_breaking(before[name])
            changed = True
    causes = {
        name: [d for d in local_dependencies(packages[name], packages) if broken(d)]
        for name in raised
    }
    return raised, causes, shared


def set_package_version(text: str, old: str, new: str) -> str:
    head, marker, rest = text.partition("[package]")
    body, following, tail = rest.partition("\n[")
    body, count = re.subn(
        rf'(?m)^(version\s*=\s*"){re.escape(old)}"', rf'\g<1>{new}"', body, count=1
    )
    if not marker or count != 1:
        raise Problem(f"no version {old} in the [package] table")
    return head + marker + body + following + tail


def set_requirements(text: str, name: str, new: str) -> str:
    """Points inline path dependencies on `name` at version `new`."""

    def update(line: str) -> str:
        key = re.match(r'\s*"?([\w-]+)"?\s*=\s*\{', line)
        if not key or not re.search(r"\bpath\s*=", line):
            return line
        package = re.search(r'\bpackage\s*=\s*"([^"]+)"', line)
        if (package[1] if package else key[1]) != name:
            return line
        return re.sub(r'(\bversion\s*=\s*"[=^~]?)[^"]*"', rf'\g<1>{new}"', line)

    return "".join(update(line) for line in text.splitlines(keepends=True))


def set_locked(text: str, name: str, old: str, new: str) -> str:
    """Moves the workspace's own `name`, which has no source, in a lockfile."""
    blocks = text.split("[[package]]\n")
    for i, block in enumerate(blocks):
        start = f'name = "{name}"\nversion = "{old}"\n'
        if block.startswith(start) and "\nsource = " not in block:
            blocks[i] = block.replace(start, f'name = "{name}"\nversion = "{new}"\n', 1)
    return "[[package]]\n".join(blocks)


def set_changelog(text: str, old: str, new: str, causes: dict[str, str]) -> str:
    """Moves the entry drafted for `old` to `new` and marks it breaking.
    release-plz sometimes drafts none, and then there is nothing to move."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if _ENTRY.match(line)), None)
    if start is None or not lines[start].startswith(f"## [{old}]"):
        return text
    number = rf"(?<![\d.]){re.escape(old)}(?![\d.]*\d)"
    heading = re.sub(number, new, lines[start])
    end = next(
        (i for i in range(start + 1, len(lines)) if _ENTRY.match(lines[i])), len(lines)
    )
    entry = lines[start + 1 : end]
    for i, line in enumerate(entry):
        if line.startswith(f"- {_UPDATED}"):
            entry[i] = f"- {BREAKING}{line.removeprefix('- ')}"
            break
    else:
        while entry and not entry[-1].strip():
            entry.pop()
        moved = ", ".join(f"{name} {version}" for name, version in causes.items())
        entry += ["", "### Dependencies", "", f"- {BREAKING}moved to {moved}"]
        if end < len(lines):
            entry.append("")
    return "\n".join(lines[:start] + [heading] + entry + lines[end:]) + "\n"


def rewrite(path: Path, change) -> None:
    text = path.read_text(encoding="utf-8")
    new = change(text)
    if new != text:
        path.write_text(new, encoding="utf-8")


def check_requirements(raised: dict[str, str]) -> None:
    """Reads the manifests back through cargo, so a form of dependency this
    doesn't rewrite stops the run instead of shipping."""
    _, packages = workspace()
    for name, new in raised.items():
        if packages[name]["version"] != new:
            raise Problem(f"{name} is at {packages[name]['version']}, not {new}")
        for package in packages.values():
            for d in package["dependencies"]:
                if d["name"] != name or not d.get("path") or d["req"] == "*":
                    continue
                if d["req"].lstrip("=^~") != new:
                    raise Problem(f"{package['name']} still asks for {name} {d['req']}")


def raise_dependents(base: str) -> dict[str, tuple[str, str]]:
    """Corrects the checked-out release branch. Returns each raised crate's
    drafted and corrected versions."""
    root, packages = workspace()
    raised, causes, shared = plan(packages, base_versions(base, root, packages))
    for name in shared:
        print(
            f"::warning::{name} depends on a crate with a breaking release but "
            "inherits the workspace's version. Raise the workspace's version by hand."
        )
    if not raised:
        return {}
    drafted = {name: packages[name]["version"] for name in raised}
    manifests = {Path(p["manifest_path"]) for p in packages.values()}
    manifests.add(root / "Cargo.toml")
    tracked = run("git", "ls-files", "*Cargo.lock").splitlines()
    lockfiles = [Path(name) for name in tracked if Path(name).name == "Cargo.lock"]
    for name, new in raised.items():
        old = drafted[name]
        own = Path(packages[name]["manifest_path"])
        because = {d: raised.get(d, packages[d]["version"]) for d in causes[name]}
        try:
            rewrite(own, lambda text: set_package_version(text, old, new))
            changelog = own.parent / "CHANGELOG.md"
            if changelog.is_file():
                rewrite(changelog, lambda text: set_changelog(text, old, new, because))
        except Problem as problem:
            raise Problem(f"{name}: {problem}") from None
        for manifest in manifests:
            rewrite(manifest, lambda text: set_requirements(text, name, new))
        for lockfile in lockfiles:
            rewrite(lockfile, lambda text: set_locked(text, name, old, new))
        print(
            f"{name}: {old} -> {new}, because it depends on "
            + ", ".join(f"{d} {version}" for d, version in because.items())
        )
    check_requirements(raised)
    return {name: (drafted[name], new) for name, new in raised.items()}


def correct_body(body: str, raised: dict[str, tuple[str, str]]) -> str:
    """The release pull request's text with the corrected versions."""
    for name, (old, new) in raised.items():
        body = re.sub(
            rf"(?m)^(\* `{re.escape(name)}`: \S+ -> ){re.escape(old)}(?=\s|$)",
            rf"\g<1>{new} (raised: breaking dependency)",
            body,
        )
        link = re.escape(f"{name}-v{old}")
        body = re.sub(
            rf"\[{re.escape(old)}\](\([^)\s]*\.\.\.){link}\)",
            rf"[{new}]\g<1>{name}-v{new})",
            body,
        )
    return body
