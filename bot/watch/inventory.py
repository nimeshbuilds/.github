"""Package identity evidence from first-party manifests. Parsing never installs packages."""

import json
from pathlib import PurePosixPath
import re
import tomllib


MAX_COMPONENTS = 8000
MAX_MANIFEST_BYTES = 2 * 1024 * 1024
EXCLUDED = {
    ".git", ".venv", "venv", "node_modules", "vendor", "vendored", "upstream", "third_party",
    "third-party", "docs", "examples", "example", "test", "tests", "fixtures", "__fixtures__", "testdata",
    "dist", "build", "target", "coverage", ".next", "__snapshots__",
}
SUPPORTED = {
    "package.json", "package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "pyproject.toml", "go.mod",
}
REQUIREMENTS = re.compile(r"requirements(?:[-_.][A-Za-z0-9_.-]+)?\.txt")
NPM_NAME = re.compile(r"(?:@[a-zA-Z0-9._-]+/)?[a-zA-Z0-9][a-zA-Z0-9._-]*")
PYPI_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")
GO_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+~-]*(?:/[A-Za-z0-9][A-Za-z0-9._+~-]*)+")
EXACT = re.compile(r"v?[0-9][A-Za-z0-9.!+_-]*")
PY_REQUIREMENT = re.compile(r"([a-zA-Z0-9][a-zA-Z0-9._-]*)(?:\[[a-zA-Z0-9_., -]+\])?\s*(.*)")


def manifest_path(path):
    if not isinstance(path, str) or len(path) > 300 or not re.fullmatch(r"[A-Za-z0-9@._+/ -]+", path):
        return False
    p = PurePosixPath(path)
    if p.is_absolute() or any(part.lower() in EXCLUDED or part == ".." for part in p.parts):
        return False
    return (p.name in SUPPORTED or bool(REQUIREMENTS.fullmatch(p.name))
            or (p.parent.name == "requirements" and p.suffix == ".txt"))


def package_key(ecosystem, name):
    if not isinstance(name, str) or len(name) > 200:
        return None
    if ecosystem == "pip":
        ecosystem = "pypi"
    if ecosystem == "pypi" and PYPI_NAME.fullmatch(name):
        return ecosystem, re.sub("[-._]+", "-", name).lower()
    if ecosystem == "npm" and NPM_NAME.fullmatch(name):
        return ecosystem, name
    if ecosystem == "go" and GO_NAME.fullmatch(name) and "." in name.split("/")[0]:
        return ecosystem, name
    return None


def exact_version(value):
    if isinstance(value, str) and len(value) <= 96 and EXACT.fullmatch(value):
        return value
    return None


def npm_manifest(name, text):
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("invalid npm manifest")
    if name == "package.json":
        for section in ("dependencies", "optionalDependencies", "peerDependencies", "devDependencies"):
            for package, spec in data.get(section, {}).items():
                if isinstance(spec, str) and spec.startswith("npm:"):
                    # Npm aliases use the underlying registry name.
                    target = re.fullmatch(r"npm:(@[^/]+/[^@]+|[^@]+)(?:@(.+))?", spec)
                    if target:
                        package, spec = target.groups()
                yield "npm", package, exact_version(spec), "declared"
        return
    if isinstance(data.get("packages"), dict):
        for key, item in data["packages"].items():
            if not isinstance(item, dict) or item.get("link") or "/node_modules/" not in "/" + key:
                continue
            if item.get("inBundle") or (item.get("resolved") or "").startswith(("file:", "git+", "link:")):
                continue
            package = item.get("name") or key.split("node_modules/")[-1]
            yield "npm", package, exact_version(item.get("version")), "locked"
        return
    if data.get("lockfileVersion", 1) != 1 or not isinstance(data.get("dependencies"), dict):
        raise ValueError("unsupported npm lockfile")
    stack = [data["dependencies"]]
    while stack:
        for package, item in stack.pop().items():
            if not isinstance(item, dict):
                continue
            if isinstance(item.get("dependencies"), dict):
                stack.append(item["dependencies"])
            version = exact_version(item.get("version"))
            if version:
                yield "npm", package, version, "locked"


def pnpm_manifest(text):
    # Interpret the canonical v9 package-key section only, without a YAML dependency.
    if not re.search(r"(?m)^lockfileVersion:\s*['\"]?9(?:\.0)?['\"]?\s*$", text):
        raise ValueError("unsupported pnpm lockfile")
    section = False
    for line in text.splitlines():
        if line and not line[0].isspace() and not line.startswith("#"):
            section = line == "packages:"
        elif section and line.startswith("  ") and not line.startswith("   "):
            entry = re.fullmatch(r"  (.+):(?: *\{\})? *", line)
            if not entry:
                continue
            key = entry[1].strip("'\"")
            package, sep, version = key.partition("(")[0].rpartition("@")
            if sep and exact_version(version):
                yield "npm", package, version, "locked"


def python_requirement(spec):
    if not isinstance(spec, str):
        return None
    spec = spec.split("#", 1)[0].split(";", 1)[0].strip()
    m = PY_REQUIREMENT.fullmatch(spec)
    if not m or "://" in spec or " @ " in spec or spec.startswith(("-", "/", ".")):
        return None
    name, tail = m.groups()
    tail = tail.split(" --hash=", 1)[0].strip()
    if tail and tail[0] not in "(=<>~!":
        return None
    pin = re.fullmatch(r"\(?==\s*([^()\s*]+)\)?", tail)
    return "pypi", name, exact_version(pin[1]) if pin else None, "declared"


def python_manifest(name, text):
    if name == "pyproject.toml":
        data = tomllib.loads(text)
        project = data.get("project", {})
        groups = [project.get("dependencies", []), *project.get("optional-dependencies", {}).values(),
                  *data.get("dependency-groups", {}).values()]
        for group in groups:
            if not isinstance(group, list):
                raise ValueError("invalid Python dependency group")
            for spec in group:
                record = python_requirement(spec)
                if record:
                    yield record
        if "tool" in data and "poetry" in data["tool"] and "dependencies" not in project:
            raise ValueError("Poetry dependency declarations require separate review")
    else:
        for line in text.splitlines():
            record = python_requirement(line)
            if record:
                yield record


def go_manifest(text):
    block = False
    for line in text.splitlines():
        parts = line.split("//", 1)[0].strip().split()
        if parts == ["require", "("]:
            block = True
        elif parts == [")"]:
            block = False
        else:
            if parts[:1] == ["require"]:
                parts = parts[1:]
            elif not block:
                continue
            if len(parts) == 2:
                yield "go", parts[0], exact_version(parts[1]), "declared"


def collect_components(files):
    components, parsed, unparsed = {}, [], []
    truncated = False
    for path in sorted(p for p in files if manifest_path(p)):
        text = files[path]
        if not isinstance(text, str) or len(text.encode("utf-8", errors="replace")) > MAX_MANIFEST_BYTES:
            unparsed.append(path)
            continue
        name = PurePosixPath(path).name
        if name == "pnpm-lock.yaml":
            records = pnpm_manifest(text)
        elif name.endswith(".json"):
            records = npm_manifest(name, text)
        elif name == "go.mod":
            records = go_manifest(text)
        else:
            records = python_manifest(name, text)
        try:
            for ecosystem, raw_name, version, evidence in records:
                key = package_key(ecosystem, raw_name)
                if not key:
                    continue
                identity = (*key, version, evidence, path)
                if identity in components:
                    continue
                if len(components) >= MAX_COMPONENTS:
                    truncated = True
                    break
                components[identity] = {"ecosystem": key[0], "name": key[1], "version": version,
                                        "evidence": evidence, "path": path}
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            unparsed.append(path)
            continue
        parsed.append(path)
    return {"components": list(components.values()), "coverage": {
        "files_parsed": parsed, "files_unparsed": unparsed, "truncated": truncated,
    }}


def match_advisories(components, signals):
    """Match only package identities. Version intervals and release inclusion require review."""
    if isinstance(components, dict):
        components = components["components"]
    by_package = {}
    for comp in components:
        key = package_key(comp["ecosystem"], comp["name"])
        if key:
            by_package.setdefault(key, []).append(comp)
    results = []
    for signal in signals:
        if signal.get("source") != "github_reviewed":
            continue
        applicable = {}
        for entry in signal.get("packages", []):
            key = package_key(entry.get("ecosystem"), entry.get("name"))
            if key in by_package:
                ranges = applicable.setdefault(key, [])
                versions = {"affected_range": entry.get("affected_range"), "fixed_version": entry.get("fixed_version")}
                if versions not in ranges:
                    ranges.append(versions)
        for key, ranges in applicable.items():
            for comp in by_package[key]:
                results.append({**comp, "advisory_id": signal["id"], "advisory_ranges": ranges,
                                "status": "package_identity_candidate"})
    return results
