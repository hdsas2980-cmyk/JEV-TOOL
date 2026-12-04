"""Explicit target backups in isolated temporary installations."""
import json
from contextlib import closing
import pytest
from jev_workspace import data_management
from jev_workspace.collection.backups import create, preview
from jev_workspace.collection.resources import Resources
from jev_workspace.collection.repository import CollectionConflict
from jev_workspace.collection.activity import activity, CollectionBusy
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.db_drivers import sqlite_connect


@pytest.fixture
def target(tmp_path):
    with closing(KingdeeStore(tmp_path/"sqlite.db")) as store:
        resources=Resources(store)
        resources.save_resource(0,"targets","a",{"name":"隔离采集库","engine":"sqlite","database":"BusinessFacts"})
        sink=resources.target_store(tmp_path,"a");sink.initialize()
        sink.write_records([{"ding_userid":"synthetic","payload":{"id":1,"userId":"synthetic"}}],"test")
        yield store, resources, tmp_path


def test_preview_readonly_and_backup_restores_custom_sqlite_scope(target):
    store,resources,root=target
    result=preview(resources,"a")
    assert result["database"]=="BusinessFacts" and not result["core_included"]
    assert not (root/"backups").exists()
    before=(root/"BusinessFacts.db").read_bytes()
    result=create(store,root,"a",1,confirm=True)
    assert result["verified"] and result["files"]==1 and not result["target_changed"]
    assert (root/"BusinessFacts.db").read_bytes()==before
    folder=root/"backups"/result["id"]
    manifest=json.loads((folder/"manifest.json").read_text("utf-8"))
    assert [item["path"] for item in manifest["files"]]==["BusinessFacts.db"]
    with closing(sqlite_connect(folder/"BusinessFacts.db")) as db:
        assert db.execute('SELECT COUNT(*) FROM DingDingAttendanceRecordTable').fetchone()[0]==1
    assert data_management.verify_backup(root,result["id"])["verified"]
    manifest["collection_target"]["database"]="../sqlite"
    (folder/"manifest.json").write_text(json.dumps(manifest),encoding="utf-8")
    with pytest.raises(ValueError): data_management.verify_backup(root,result["id"])


def test_confirmation_revision_activity_and_missing_file_fail_closed(target):
    store,_,root=target
    with pytest.raises(ValueError): create(store,root,"a",1,confirm=False)
    with pytest.raises(CollectionConflict): create(store,root,"a",0,confirm=True)
    with activity.work():
        with pytest.raises(CollectionBusy): create(store,root,"a",1,confirm=True)
    assert not (root/"backups").exists()
    (root/"BusinessFacts.db").unlink()
    with pytest.raises(ValueError,match="备份未完成"): create(store,root,"a",1,confirm=True)
    assert not (root/"BusinessFacts.db").exists()


def test_external_backup_uses_selected_target_and_redacts_failures(target,monkeypatch):
    store,resources,root=target
    resources.save_resource(1,"targets","remote",{"name":"remote","engine":"mysql","database":"CustomDB",
        "host":"127.0.0.1","port":3306,"username":"synthetic","password":"SECRET_SYNTHETIC","tls_ca":"test-ca.pem"})
    (root/"jev.env").write_text('JEV_STORAGE_BACKUP_TOOL="C:/tools/mysqldump.exe"',encoding="utf-8")
    def fail(root,saved,reason):
        assert saved["JEV_STORAGE_DATABASE"]=="CustomDB"
        assert saved["JEV_STORAGE_PASSWORD"]=="SECRET_SYNTHETIC"
        assert saved["JEV_STORAGE_BACKUP_TOOL"]=="C:/tools/mysqldump.exe"
        raise RuntimeError("SECRET_SYNTHETIC")
    monkeypatch.setattr(data_management,"_external_backup",fail)
    with pytest.raises(ValueError) as error: create(store,root,"remote",2,confirm=True)
    assert "SECRET_SYNTHETIC" not in str(error.value)
    assert not (root/"CustomDB.db").exists()


def test_backup_api_requires_cookie_csrf_and_confirmation(admin):
    resources=Resources(admin.app.state.kingdee_service.store)
    resources.save_resource(0,"targets","a",{"name":"test","database":"Facts"})
    resources.target_store(admin.app.state.settings.root,"a").initialize()
    response=admin.get('/v1/collection/targets/backup?identifier=a')
    assert response.status_code==200
    token=admin.headers.pop('X-JEV-CSRF')
    assert admin.post('/v1/collection/targets/backup?identifier=a',json={"expected_revision":1,"confirm":True}).status_code==403
    admin.headers['X-JEV-CSRF']=token
    assert admin.post('/v1/collection/targets/backup?identifier=a',json={"expected_revision":1}).status_code==422
    response=admin.post('/v1/collection/targets/backup?identifier=a',json={"expected_revision":1,"confirm":True})
    assert response.status_code==200,response.text
    assert response.json()["verified"] and "path" not in response.json()
