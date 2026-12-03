"""Public invocation receipt CAS/reopen on disposable MSSQL/MySQL core stores."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest

from jev_workspace.collection.public_runs import PREFIX, identity, update
from jev_workspace.collection.record_store import quoted
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.security import Session
from jev_workspace.storage_external import connect_external, create_target_schema


@pytest.mark.parametrize("engine", ["mssql", "mysql"])
def test_receipt_single_reservation_and_terminal_state_survive_reopen(tmp_path, engine):
    path = os.getenv("COLLECTION_TEST_TARGET_CONFIG")
    if not path:
        pytest.skip("Explicit isolated external configuration required")
    saved = json.loads(Path(path).read_text("utf-8"))[engine]
    server = {"JEV_STORAGE_TARGET":engine,"JEV_STORAGE_DATABASE":"master" if engine=="mssql" else "information_schema"}
    for key in ("HOST","PORT","USERNAME","PASSWORD","TLS_CA"):
        server["JEV_STORAGE_"+key]=saved.get("JEV_COLLECTION_"+key,"")
    name="JEVReceiptTest"+uuid4().hex
    target=server|{"JEV_STORAGE_DATABASE":name}
    created=False
    def connect():
        return KingdeeStore(tmp_path/"must-not-create.db",engine=engine,external_config=target)
    try:
        with closing(connect_external(server,autocommit=True)) as db, closing(db.cursor()) as cur:
            cur.execute("CREATE DATABASE "+quoted(name,engine)+(" CHARACTER SET utf8mb4" if engine=="mysql" else ""))
            created=True
        with closing(connect_external(target)) as db:
            assert create_target_schema(db,engine)["contract_ok"]
        run_id,actor=identity(Session("",0,"admin","admin"),"external-request-0001")
        key=PREFIX+run_id
        receipt={"schema_version":1,"actor":actor,"task_id":"isolated-task","version":1,
                 "run":{"id":run_id,"status":"reserved"}}
        barrier=Barrier(2)
        def reserve(_):
            with closing(connect()) as store:
                barrier.wait(timeout=10)
                try:
                    store.compare_and_put_setting(key,None,receipt)
                    return True
                except ValueError:
                    return False
        with ThreadPoolExecutor(2) as pool:
            assert sum(pool.map(reserve,range(2)))==1
        with closing(connect()) as store:
            update(store,run_id,status="completed",result={"collected":3,"stored":3})
            store.put_setting("collection-runs-v1",[])
        with closing(connect()) as store:
            assert store.setting(key)["run"]["status"]=="completed"
            assert store.setting(key)["run"]["result"]=={"collected":3,"stored":3}
            from threading import RLock
            from types import SimpleNamespace

            from jev_workspace.collection.receipt_management import (
                archive,
                detail,
                page,
            )
            service=SimpleNamespace(store=store,_jobs={},_lock=RLock())
            owner=Session("",0,"admin","admin")
            original=store.setting(key)["run"]
            shown=detail(service,owner,run_id)
            archived=archive(service,owner,run_id,shown["fingerprint"],confirm=True,note="isolated receipt review")
            assert archived["archive"]["observed_status"]=="completed"
            assert store.setting(key)["run"]==original
            for n in range(52):
                item_id=f"{n:032x}"
                store.put_setting(PREFIX+item_id,{"actor":actor,"task_id":"isolated-task","version":1,
                                  "run":{"id":item_id,"status":"completed"}})
            first=page(service,owner)
            second=page(service,owner,after=first["next_after"])
            assert len(first["items"])==50 and len(second["items"])==3 and second["next_after"] is None
        with closing(connect()) as store:
            assert store.setting(key)["archive"]["note"]=="isolated receipt review"
            assert store.setting(key)["run"]["status"]=="completed"
        assert not (tmp_path/"must-not-create.db").exists()
    finally:
        if created:
            assert name.startswith("JEVReceiptTest") and len(name)==46
            with closing(connect_external(server,autocommit=True)) as db, closing(db.cursor()) as cur:
                cur.execute("DROP DATABASE "+quoted(name,engine))
                cur.execute("SELECT name FROM sys.databases WHERE name=%s" if engine=="mssql" else "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s",(name,))
                assert cur.fetchone() is None
