import importlib.util
import json
from pathlib import Path

BACKEND = Path(__file__).parents[1]
SCRIPT = BACKEND / "packaging" / "generate_release_metadata.py"


def load_module():
    spec = importlib.util.spec_from_file_location("jev_release_metadata", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_release_metadata_contains_pinned_security_upgrades(tmp_path):
    module = load_module()
    bom, lock = module.generate(tmp_path)
    assert bom["bomFormat"] == "CycloneDX"
    assert bom["specVersion"] == "1.5"
    pins = {line.lower() for line in lock}
    assert "pillow==13.0.0" in pins
    assert "opentelemetry-api==1.45.2" in pins
    saved = json.loads((tmp_path / "SBOM.cyclonedx.json").read_text(encoding="utf-8"))
    assert saved["metadata"]["component"]["name"] == "JEV Workspace"
