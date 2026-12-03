"""The collection-only Runtime never reactivates saved legacy schedules."""
import os
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from jev_workspace.app import create_app
from jev_workspace.config import Settings
from jev_workspace.module_settings import RECORD, _decode
from jev_workspace.releases.data_compatibility import collection_capabilities


def test_old_env_flags_do_not_construct_legacy_service(tmp_path, monkeypatch):
    import importlib.util
    assert importlib.util.find_spec("jev_workspace.core.services.attendance") is None
    env = tmp_path / 'jev.env'
    env.write_text('JEV_ATTENDANCE_SCHEDULER_ENABLED=true\nJEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP=true\nJEV_DINGTALK_APP_KEY=offline-fixture\n')
    monkeypatch.setenv('JEV_ATTENDANCE_SCHEDULER_ENABLED', 'true')
    app = create_app(Settings(root=tmp_path))
    with TestClient(app):
        assert app.state.legacy_attendance_retired
        assert not hasattr(app.state, 'attendance_service')
        assert app.state.collection_service.legacy_retired
        assert app.state.collection_service.legacy is None
        assert not any(key.startswith(('JEV_ATTENDANCE_', 'JEV_DINGTALK_')) for key in app.state.module_effective)
        assert 'JEV_ATTENDANCE_SCHEDULER_ENABLED' not in os.environ
        values, _ = _decode(app.state.kingdee_service.store.setting(RECORD))
        assert values['JEV_ATTENDANCE_SCHEDULER_ENABLED'] == 'true'
        assert values['JEV_DINGTALK_APP_KEY'] == 'offline-fixture'
        assert not (tmp_path / 'JEV_SC.db').exists()


def test_retirement_capability_is_strict_and_required():
    value = {'schema': 1, 'tasks': {}, 'attendance_retirement_contract': 1}
    assert 'collection_attendance_retirement_v1' in collection_capabilities(json.dumps(value))
    for invalid in [True, 2, '1', None]:
        with pytest.raises(ValueError):
            collection_capabilities(json.dumps(dict(value, attendance_retirement_contract=invalid)))


def test_retired_public_paths_are_absent_from_openapi(app):
    assert not any(path.startswith('/v1/attendance/') for path in app.openapi()['paths'])
    source = (Path(__file__).parents[1] / 'src/jev_workspace/runtime.py').read_text(encoding='utf-8')
    assert 'AttendanceService' not in source


@pytest.mark.parametrize("action", ["collection-status", "collection-test", "collection-initialize", "collection-migrate"])
def test_retired_collection_commands_are_not_advertised_or_accepted(tmp_path, action):
    from jev_workspace.cli import main
    with pytest.raises(SystemExit) as error:
        main(["--root",str(tmp_path),"--desktop-control",action])
    assert error.value.code==2
    assert not list(tmp_path.iterdir())


def test_legacy_desktop_collection_dispatch_is_not_shipped():
    from jev_workspace import collection_management
    assert not hasattr(collection_management,"dispatch")
    source=Path(__file__).parents[1]/"src/jev_workspace/core/services/attendance.py"
    assert not source.exists()
