"""Compare local package metadata with the checked-out manifests, without network calls."""
from collections import deque
from importlib.metadata import PackageNotFoundError, distribution
import json
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[2]


def python_inventory():
    # Both root manifests are read here, so the -r directive is already covered.
    pending = deque()
    for filename in ("requirements-api.txt", "requirements.txt"):
        for raw in (ROOT / filename).read_text(encoding="utf-8").splitlines():
            item = raw.partition("#")[0].strip()
            if item and item != "-r requirements.txt":
                pending.append(Requirement(item))
    checked, versions, issues = set(), {}, set()
    count = 0
    while pending:
        req = pending.popleft()
        name = canonicalize_name(req.name)
        count += 1
        try:
            pkg = distribution(name)
        except PackageNotFoundError:
            issues.add(f"{name} missing")
            continue
        versions[name] = pkg.version
        if not req.specifier.contains(pkg.version, prereleases=True):
            issues.add(f"{name} version outside requested range")
        identity = name, tuple(sorted(req.extras))
        if identity in checked:
            continue
        checked.add(identity)
        for child in map(Requirement, pkg.requires or ()):
            if not child.marker or any(child.marker.evaluate({"extra": extra}) for extra in req.extras | {""}):
                pending.append(child)
    return {"checks": count, "versions": versions, "issues": sorted(issues)}


def frontend_inventory():
    directory = ROOT / "prototype"
    lock = json.loads((directory / "package-lock.json").read_text(encoding="utf-8"))
    packages = lock["packages"]
    manifest = json.loads((directory / "package.json").read_text(encoding="utf-8"))
    issues = []
    for field in ("dependencies", "devDependencies"):
        if manifest.get(field) != packages[""].get(field):
            issues.append(f"{field} differs from lock")
    installed = integrity = 0
    for path, entry in packages.items():
        if not path:
            continue
        if not path.startswith("node_modules/") or ".." in Path(path).parts:
            raise ValueError("Expected a local package in node_modules")
        if entry.get("integrity"):
            integrity += 1
        else:
            issues.append(f"{path} no integrity metadata")
        metadata = directory / path / "package.json"
        if not metadata.is_file():
            if not entry.get("optional"):
                issues.append(f"{path} missing")
            continue
        installed += 1
        if json.loads(metadata.read_text(encoding="utf-8"))["version"] != entry["version"]:
            issues.append(f"{path} differs from lock")
    return {"installed": installed, "locked": len(packages) - 1, "integrity_fields": integrity, "issues": issues}


if __name__ == "__main__":
    result = {"python": python_inventory(), "frontend": frontend_inventory()}
    print(json.dumps(result, sort_keys=True, indent=2))
    raise SystemExit(int(any(item["issues"] for item in result.values())))
