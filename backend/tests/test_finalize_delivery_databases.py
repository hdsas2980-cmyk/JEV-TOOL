import importlib.util
import sqlite3
from pathlib import Path
from contextlib import closing

spec=importlib.util.spec_from_file_location("finalize_databases",Path(__file__).parents[1]/"packaging/finalize_databases.py")
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)

def test_finalize_preserves_rows_and_readonly_checks_create_no_sidecars(tmp_path):
    path=tmp_path/"sqlite.db"
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("create table saved(v)")
        db.execute("insert into saved values ('accepted configuration')")
        db.commit()
    assert module.finalize(tmp_path)==["sqlite.db"]
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
        assert db.execute("select v from saved").fetchone()[0]=='accepted configuration'
        assert db.execute("pragma journal_mode").fetchone()[0]=='delete'
    assert not Path(str(path)+'-wal').exists()
    assert not Path(str(path)+'-shm').exists()
