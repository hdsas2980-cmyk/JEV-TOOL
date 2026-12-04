import re
from pathlib import Path

from jev_workspace.version import WINDOWS_VERSION, __version__


def test_python_project_and_windows_versions_match():
    backend = Path(__file__).parents[1]
    pyproject = (backend / "pyproject.toml").read_text(encoding="utf-8")
    version_file = (backend / "packaging" / "jev-version.txt").read_text(encoding="utf-8")
    assert f'version = "{__version__}"' in pyproject
    assert f"filevers={WINDOWS_VERSION}".replace(" ", "") in version_file.replace(" ", "")
    assert f"StringStruct('ProductVersion', '{__version__}')" in version_file
    assert f"StringStruct('FileVersion', '{__version__}.0')" in version_file
    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__)
