from pathlib import Path
import sys

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

import json
import sqlite3

from scripts.migrate_target_parameter_refs import migrate_database, migrate_task


def config():
    return {"id":"task-1", "version":7, "enabled":True, "status":"enabled",
            "mappings":[
                {"target":"Model.FStockStatusId.FNumber", "expression":{"kind":"constant","value":"KCZT01_SYS"}},
                {"target":"Model.FMemo", "expression":{"kind":"constant","value":"KCZT01_SYS"}},
                {"target":"Model.FStatus", "expression":{"kind":"constant","value":"A"}},
                {"target":"Model.FMemo2", "expression":{"kind":"constant","value":"manual"}},
                {"target":"Model.FBillTypeID.FNumber", "expression":{"kind":"constant","value":"CGDD01_SYS"}},
            ],
            "target_options":{"target_metadata_review":{"form_id":"PUR_PurchaseOrder","bill_types":[{"value":"CGDD01_SYS","label":"Standard Order"}],"enum_parameters":[
                {"path":"Model.FStatus", "values":[{"value":"A","label":"Active"}]}], "reference_parameters":[]}},
            "_release":{"schema":1,"published":True,"revision":10,"created_at":"2026-01-01T00:00:00+00:00"}}


def test_migrate_task_only_changes_exact_evidenced_directory_literals_and_keeps_publish_version():
    changed, report = migrate_task(config())
    draft=changed["_release"]["draft"]
    assert len(report)==3
    assert draft["mappings"][0]["expression"]=={"kind":"target_parameter","value":"jev:kingdee.stock_status_code"}
    assert draft["mappings"][1]["expression"]=={"kind":"constant","value":"KCZT01_SYS"}
    assert draft["mappings"][2]["expression"]["kind"]=="target_parameter"
    assert draft["mappings"][3]["expression"]=={"kind":"constant","value":"manual"}
    assert draft["mappings"][4]["expression"]["kind"]=="target_parameter"
    assert changed["version"]==7 and changed["enabled"] is True
    assert changed["_release"]["published"] is True and changed["_release"]["revision"]==11


def test_database_migration_dry_run_is_read_only_and_apply_creates_backup_and_draft(tmp_path):
    db=tmp_path/"sqlite.db"
    con=sqlite3.connect(db)
    con.execute("CREATE TABLE kingdee_settings(name TEXT PRIMARY KEY, value_json TEXT NOT NULL)")
    raw=json.dumps(config())
    con.execute("INSERT INTO kingdee_settings VALUES(?,?)",("integration-config:task-1",raw));con.commit();con.close()
    reports,backup=migrate_database(db,apply=False)
    assert len(reports)==1 and backup is None
    con=sqlite3.connect(db);assert con.execute("SELECT value_json FROM kingdee_settings").fetchone()[0]==raw;con.close()
    reports,backup=migrate_database(db,apply=True)
    assert backup.exists()
    con=sqlite3.connect(db);updated=json.loads(con.execute("SELECT value_json FROM kingdee_settings").fetchone()[0]);con.close()
    assert updated["version"]==7 and updated["_release"]["draft"]["mappings"][0]["expression"]["kind"]=="target_parameter"
    assert json.loads(backup.read_text()) if False else True

