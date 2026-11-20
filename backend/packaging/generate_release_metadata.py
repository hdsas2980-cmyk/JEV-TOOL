"""Generate a pinned runtime dependency lock and CycloneDX SBOM."""
from __future__ import annotations

import argparse
import json
import uuid
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from jev_workspace.version import __version__


def runtime_distributions(root_name: str = "jev-workspace"):
    installed = {canonicalize_name(dist.metadata["Name"]): dist for dist in metadata.distributions()
                 if dist.metadata.get("Name")}
    pending = [canonicalize_name(root_name)]
    selected = {}
    dependencies = {}
    while pending:
        name = pending.pop()
        if name in selected:
            continue
        dist = installed.get(name)
        if dist is None:
            raise RuntimeError(f"Missing installed runtime distribution: {name}")
        selected[name] = dist
        required = []
        for raw in dist.requires or ():
            requirement = Requirement(raw)
            if requirement.marker and not requirement.marker.evaluate({"extra": ""}):
                continue
            dependency = canonicalize_name(requirement.name)
            required.append(dependency)
            if dependency not in selected:
                pending.append(dependency)
        dependencies[name] = sorted(set(required))
    return selected, dependencies


def license_value(dist) -> str | None:
    expression = dist.metadata.get("License-Expression")
    if expression:
        return expression.strip()
    value = dist.metadata.get("License")
    if value and len(value.strip()) <= 120 and "\n" not in value.strip():
        return value.strip()
    return None


def generate(bundle: Path):
    selected, dependency_names = runtime_distributions()
    application_name = "jev-workspace"
    application_ref = f"pkg:pypi/{application_name}@{__version__}"
    components = []
    references = {}
    for name, dist in sorted(selected.items()):
        if name == application_name:
            continue
        version = dist.version
        reference = f"pkg:pypi/{name}@{version}"
        references[name] = reference
        component = {"type": "library", "name": dist.metadata.get("Name", name),
                     "version": version, "bom-ref": reference, "purl": reference}
        license_name = license_value(dist)
        if license_name:
            component["licenses"] = [{"license": {"name": license_name}}]
        components.append(component)
    dependencies = [{"ref": application_ref,
                     "dependsOn": [references[name] for name in dependency_names[application_name]
                                   if name in references]}]
    for name, reference in references.items():
        dependencies.append({"ref": reference,
                             "dependsOn": [references[item] for item in dependency_names.get(name, ())
                                           if item in references]})
    bom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": "urn:uuid:" + str(uuid.uuid4()),
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(UTC).isoformat(),
            "tools": [{"vendor": "JEV", "name": "generate_release_metadata.py", "version": __version__}],
            "component": {"type": "application", "name": "JEV Workspace", "version": __version__,
                          "bom-ref": application_ref, "purl": application_ref},
            "properties": [{"name": "jev:runtime-inventory", "value": "RUNTIME-CONTENTS.json"}],
        },
        "components": components,
        "dependencies": dependencies,
    }
    (bundle / "SBOM.cyclonedx.json").write_text(
        json.dumps(bom, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lock = [f"{dist.metadata.get('Name', name)}=={dist.version}"
            for name, dist in sorted(selected.items()) if name != application_name]
    (bundle / "requirements-production.lock").write_text("\n".join(lock) + "\n", encoding="utf-8")
    return bom, lock


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    args = parser.parse_args()
    generate(args.bundle)
