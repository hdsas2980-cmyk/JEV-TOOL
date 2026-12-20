"""Standalone Windows lab only: python -B scripts/nx_mm_writeback_lab.py

Never accepts a server, database or login. YP is referenced only by TOP(0) schema reads.
Use installed pyodbc and the repository backend dependencies. No HTTP or JEV startup.
"""

import hashlib
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pyodbc

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend/src"))
sys.path.append(str(ROOT / "backend/.venv/Lib/site-packages"))
from jev_workspace.core.api.integration_trigger import _external_writeback_payload
from jev_workspace.core.integrations import entry_receipts, org_storage
from jev_workspace.core.kingdee.mapping import fingerprint

SQL_PATH = ROOT / "docs/development/NX-JEV-精简回填-SQL2012-20261217.sql"
SQL = SQL_PATH.read_text(encoding="utf-8-sig")
SUFFIX = uuid4().hex
NX, JEV = ("JevMM_" + name + "_" + SUFFIX for name in ("NX", "JEV"))
pyodbc.pooling = False
PASS = Counter()

DISABLED = "(N'',0,N'',N'',N'') /* disabled */"
ROUTES = ",".join(f"(N'{NX}',{rt},N'01',N'test-source',N'test-account')" for rt in (112, 181))


def connect(name):
    assert name in ("master", NX, JEV)
    db = pyodbc.connect(
        "Driver={ODBC Driver 17 for SQL Server};Server=lpc:localhost;"
        f"Database={name};Trusted_Connection=yes;APP=JevMM_Isolated;",
        autocommit=True,
        timeout=4,
    )
    assert tuple(db.execute("SELECT CONNECTIONPROPERTY('net_transport'),DB_NAME()").fetchone()) == (
        "Shared memory",
        name,
    )
    db.execute("SET LOCK_TIMEOUT 4000")
    return db


class ProjectionCursor:
    """Only adapt pymssql placeholders to ODBC; execute the product projector verbatim."""

    def __init__(self, db):
        self.db = db

    def cursor(self):
        return closing(self)

    def close(self):
        pass

    def execute(self, sql, args):
        self.db.execute(sql.replace("%s", "?"), args)

    def executemany(self, sql, rows):
        self.db.cursor().executemany(sql.replace("%s", "?"), rows)


def provision(nx, jev):
    for name in ("MMPO", "MMPOD", "IO", "IOD"):
        nx.execute(f"SELECT TOP (0) * INTO dbo.[{name}] FROM [YP].dbo.[{name}]")
        if name in ("MMPO", "IO"):
            nx.execute(f"ALTER TABLE dbo.[{name}] ADD orgID nvarchar(32) NULL")
            nx.execute(f"CREATE UNIQUE INDEX u ON dbo.[{name}](RecordID)")
            nx.execute(f"ALTER TABLE dbo.[{name}] ADD CHECK(kdStatus<>N'回滚')")
        else:
            key = "POID" if name == "MMPOD" else "IOID"
            nx.execute(f"ALTER TABLE dbo.[{name}] ADD PRIMARY KEY({key})")
            nx.execute(f"CREATE INDEX ix ON dbo.[{name}](RecordID)")
    jev.execute(org_storage.DDL)
    for view in org_storage.PROJECTION_VIEWS.values():
        jev.execute(view)
    print(
        "schema:",
        list(
            nx.execute(
                "SELECT OBJECT_NAME(object_id),COUNT(*) FROM sys.columns WHERE OBJECT_NAME(object_id) IN ('MMPO','MMPOD','IO','IOD') GROUP BY object_id"
            )
        ),
        flush=True,
    )


def install(nx, routes):
    assert SQL.count(DISABLED) == 1 and SQL.count("[JEV].dbo.V_JEV_ENTRY_RECEIPT") == 1
    nx.execute(
        "IF OBJECT_ID('dbo.SP_KD_MM_WriteBack','P') IS NOT NULL DROP PROCEDURE dbo.SP_KD_MM_WriteBack"
    )
    nx.execute(
        SQL.replace("[JEV].dbo.V_JEV_ENTRY_RECEIPT", f"[{JEV}].dbo.V_JEV_ENTRY_RECEIPT").replace(DISABLED, routes)
    )


def call(db, fields):
    sql = "EXEC dbo.SP_KD_MM_WriteBack " + ",".join("@" + k + "=?" for k in fields)
    sql = (
        "DECLARE @f int,@m nvarchar(256);"
        + sql
        + ",@OutFlag=@f OUTPUT,@OutMsg=@m OUTPUT; SELECT @f,@m,@@TRANCOUNT;"
    )
    cur = db.execute(sql, tuple(fields.values()))
    while not cur.description:
        if not cur.nextset():
            raise AssertionError("procedure returned no result")
    row = cur.fetchone()
    assert row is not None and cur.fetchone() is None
    while cur.nextset():
        assert not cur.description
    return tuple(row)


class Document:
    def __init__(self, nx, jev, template):
        self.nx, self.jev, self.rt = nx, jev, template
        self.h, self.d, self.key, self.bill, self.qty, self.form = (
            ("MMPO", "MMPOD", "POID", "poNo", "Qty", "PUR_PurchaseOrder")
            if template == 112
            else ("IO", "IOD", "IOID", "toNo", "iQty", "STK_InStock")
        )
        self.id = -template
        self.no = f"LAB-{template}"
        self.entity = entry_receipts.FORMS[self.form][0]

    def reset(self, bound=False):
        self.nx.execute(f"DELETE dbo.{self.d};DELETE dbo.{self.h}")
        self.jev.execute("DELETE FROM dbo.JEV_OrgIdentity")
        self.nx.execute(
            f"INSERT dbo.{self.h}(RecordID,RTID,{self.bill},orgID,kdCode,kdStatus,ReportStatus,memo,LastEditTime) VALUES(?,?,?,N'01',?,N'旧值',2,REPLICATE(N'长',1000),'20200101')",
            self.id,
            self.rt,
            self.no,
            777 if bound else None,
        )
        for i, k in enumerate(("L1", "L2"), 1):
            self.nx.execute(
                f"INSERT dbo.{self.d}(RecordID,{self.key},mID,{self.qty},kdEntryID,rem) VALUES(?,?,N'M',?,?,REPLICATE(N'行',1000))",
                self.id,
                k,
                i,
                800 + i if bound else (0 if i == 1 else None),
            )
        if self.rt == 181:
            self.nx.execute(
                "UPDATE dbo.IOD SET POID='UPSTREAM',kdCode=991,kdCode2=992; UPDATE dbo.IO SET kdCode2=993,PostStatus=0"
            )

    def snapshot(self):
        return tuple(
            tuple(tuple(r) for r in self.nx.execute(f"SELECT * FROM dbo.{t} ORDER BY {k}"))
            for t, k in ((self.h, "RecordID"), (self.d, self.key))
        )

    def response(self, op="save", *, project=True):
        command = "cmd-" + uuid4().hex
        scope = {
            "master": False,
            "source_id": "test-source",
            "source_table": "dbo." + self.h,
            "source_database": NX,
            "source_key": str(self.id),
            "org_code": "01",
            "account_id": "test-account",
            "form_id": self.form,
        }
        version = fingerprint([self.id, op])
        mutation = {"operation": op, "org_scope": scope}
        response = {"mutation": mutation}
        if op == "save":
            # Product matching + projector. Same material and opposite return order, never align by array index.
            previous = [
                r[0] for r in self.nx.execute(f"SELECT kdEntryID FROM dbo.{self.d} ORDER BY {self.key}")
            ]
            identity = {
                "path": "Model." + self.entity,
                "source_keys": ["L1", "L2"],
                "entries": previous,
                "entry_field": "kdEntryID",
            }
            data = {
                "Model": {
                    "FBillNo": self.no,
                    self.entity: [{"FMaterialId": {"FNumber": "M"}} for _ in range(2)],
                }
            }
            for row, old in zip(data["Model"][self.entity], previous, strict=True):
                if old:
                    row["FEntryID"] = old
            plan = entry_receipts.prepare_entries(self.form, identity, data)
            mutation["entry_plan"] = plan
            entries = [
                dict(line, FEntryID=line.get("FEntryID", 801 + i))
                for i, line in enumerate(data["Model"][self.entity])
            ]
            rows = entry_receipts.verify_entries(
                plan,
                777,
                {"NeedReturnData": [{"FID": 777, "FBillNo": self.no, self.entity: entries[::-1]}]},
            )
            response["entry_receipt"] = {"state": "ready", "rows": rows}
            if project:
                record = {
                    "state": "ready",
                    "command": command,
                    "scope": scope,
                    "number": self.no,
                    "record_id": str(self.id),
                    "version": version,
                    "fid": "777",
                    "rows": rows[::-1],
                }
                org_storage.project(ProjectionCursor(self.jev), "org-receipt:" + command, record)
        result = {
            "response": response,
            "trigger_task_id": "task-" + self.h,
            "source_record_id": str(self.id),
            "command_id": command,
            "source_version": version,
            "form_id": self.form,
            "kingdee_fid": "777",
            "kingdee_bill_no": self.no,
            "kingdee_status_verified": True,
            "kingdee_document_exists": True,
            "kingdee_document_status": "A",
            "kingdee_document_status_name": "核实" + op,
            "status": {"save": "saved", "submit": "submitted", "audit": "audited"}.get(op, "completed"),
        }
        payload = _external_writeback_payload(result)
        fields = {
            "TemplateID": self.rt,
            "RecordID": self.id,
            "OrgID": "01",
            "Operation": op,
            "FID": payload["kingdee_fid"],
            "StatusName": payload["kingdee_document_status_name"],
            "DeliveryStatus": payload["delivery_status"],
            "Verified": int(payload["kingdee_status_verified"]),
        }
        flag, token, tx = call(self.nx, {"TemplateID": self.rt, "RecordID": self.id, "OrgID": "01", "Operation": "snapshot"})
        if flag:
            assert len(token) == 64 and not tx
            fields["ExpectedSnapshot"] = token
        if op == "save":
            fields["CommandID"] = payload["command_id"]
        return fields

    def reject(self, label, fields, code):
        before = self.snapshot()
        flag, message, tx = call(self.nx, fields)
        assert flag == 0 and tx == 0 and message.startswith(str(code) + " "), (
            label,
            code,
            flag,
            message,
            tx,
        )
        assert self.snapshot() == before, label
        PASS["rejected"] += 1

    def positives(self):
        self.reset()
        for op in ("save", "submit", "withdraw", "audit", "unaudit", "save", "save"):
            fields = self.response(op)
            before = self.snapshot()
            first = before[0][0][self.header_cols.index("kdCode")] is None
            same = before[0][0][self.header_cols.index("kdStatus")] == fields["StatusName"]
            if op != "save":
                # An exclusive lock on the actual JEV projection must not block a lifecycle action.
                self.jev.execute(
                    "BEGIN TRAN; UPDATE dbo.JEV_OrgIdentity WITH(TABLOCKX) SET line_no=line_no"
                )
            try:
                result = call(self.nx, fields)
            finally:
                if op != "save":
                    self.jev.execute("ROLLBACK")
            assert result == (1, f"已核验，更新单头 {int(not same)}，分录 {2 if first else 0}", 0), result
            after = self.snapshot()
            for cols, base, final, allowed in (
                (self.header_cols, before[0], after[0], {"kdStatus", "kdCode"} if first else {"kdStatus"}),
                (self.line_cols, before[1], after[1], {"kdEntryID"} if first else set()),
            ):
                for x, y in zip(base, final, strict=True):
                    assert {c for c, a, b in zip(cols, x, y, strict=True) if a != b} <= allowed
            assert tuple(self.nx.execute(f"SELECT kdCode,kdStatus FROM dbo.{self.h}").fetchone()) == (
                777,
                fields["StatusName"],
            )
            assert [
                tuple(r)
                for r in self.nx.execute(
                    f"SELECT {self.key},kdEntryID FROM dbo.{self.d} ORDER BY {self.key}"
                )
            ] == [("L1", 801), ("L2", 802)]
            PASS["unchanged" if same else "applied"] += 1

    def check_snapshot(self):
        self.reset()
        stale = self.response()
        self.reject("missing snapshot", stale | {"ExpectedSnapshot": None}, 51208)
        self.reject("padded snapshot", stale | {"ExpectedSnapshot": stale["ExpectedSnapshot"] + " "}, 51208)
        self.nx.execute(f"UPDATE dbo.{self.d} SET {self.qty}=99")
        self.reject("same key quantity changed", stale, 51208)
        self.reset(True)
        late = self.response("audit")
        assert call(self.nx, self.response("unaudit"))[0] == 1
        self.reject("late status", late, 51208)
        self.reset()

    def run(self):
        self.header_cols = [c[0] for c in self.nx.execute(f"SELECT TOP(0) * FROM dbo.{self.h}").description]
        self.line_cols = [c[0] for c in self.nx.execute(f"SELECT TOP(0) * FROM dbo.{self.d}").description]
        self.positives()
        self.reset()
        fields = self.response()
        for field, value, code in [
            ("TemplateID", 160, 51201),
            ("RecordID", 42, 51204),
            ("OrgID", "1", 51203),
            ("OrgID", "01 ", 51203),
            ("Operation", "delete", 51201),
            ("Operation", "save ", 51201),
            ("DeliveryStatus", "submitted", 51201),
            ("DeliveryStatus", "saved ", 51201),
            ("Verified", None, 51201),
            ("Verified", 2, 51201),
            ("StatusName", " \t\n", 51201),
            ("StatusName", None, 51201),
            ("StatusName", "X" * 129, 51201),
            ("FID", 0, 51201),
            ("FID", None, 51201),
            ("FID", 778, 51205),
            ("CommandID", None, 51202),
            ("CommandID", "wrong", 51205),
            ("CommandID", fields["CommandID"].upper(), 51205),
        ]:
            self.reject(field, fields | {field: value}, code)
        self.reject("header constraint after line updates", fields | {"StatusName": "回滚"}, 547)
        self.reject("no previous FID", self.response("submit"), 51204)
        self.reset(True)
        for op in ("submit", "withdraw", "audit", "unaudit"):
            for field, value, code in [
                ("FID", 778, 51204),
                ("Verified", False, 51201),
                ("DeliveryStatus", "failed", 51201),
                ("DeliveryStatus", "unknown", 51201),
                ("CommandID", "old", 51202),
                ("StatusName", "", 51201),
            ]:
                self.reject(op + field, self.response(op) | {field: value}, code)
        for name, code, sql in [
            ("header number", 51205, f"UPDATE dbo.{self.h} SET {self.bill}='changed'"),
            ("old FID", 51204, f"UPDATE dbo.{self.h} SET kdCode=778"),
            ("negative FID", 51204, f"UPDATE dbo.{self.h} SET kdCode=-1"),
            ("not saved", 51204, f"UPDATE dbo.{self.h} SET ReportStatus=0"),
            ("wrong RTID", 51204, f"UPDATE dbo.{self.h} SET RTID=160"),
            ("line key", 51205, f"UPDATE dbo.{self.d} SET {self.key}='L3' WHERE {self.key}='L2'"),
            ("delete", 51205, f"DELETE dbo.{self.d} WHERE {self.key}='L2'"),
            ("insert", 51205, f"INSERT dbo.{self.d}(RecordID,{self.key}) VALUES({self.id},'L3')"),
            ("orphan", 51205, f"UPDATE dbo.{self.d} SET kdEntryID=801 WHERE {self.key}='L1'"),
            ("organization", 51204, f"UPDATE dbo.{self.h} SET orgID='02'"),
        ]:
            self.reset()
            fields = self.response()
            self.nx.execute(sql)
            self.reject(name, fields, 51208 if code == 51205 else code)
        for field, value in [
            ("source_id", "wrong"),
            ("source_key", "wrong"),
            ("source_database", "wrong"),
            ("org_code", "02"),
            ("record_id", "wrong"),
            ("source_table", "wrong"),
            ("entity", "wrong"),
            ("target_form", "wrong"),
            ("target_account", "wrong"),
            ("target_fid", 799),
            ("target_number", "wrong"),
            ("target_number", None),
            ("receipt_state", "bound"),
            ("source_entry_key", "l2"),
            ("source_entry_key", "L2 "),
            ("entry_id", 0),
            ("entry_id", None),
        ]:
            self.reset()
            fields = self.response()
            self.jev.execute(f"UPDATE dbo.JEV_OrgIdentity SET {field}=? WHERE line_no=0", value)
            self.reject("projection " + field, fields, 51205)
        self.reset(True)
        self.nx.execute(f"UPDATE dbo.{self.d} SET kdEntryID=NULL WHERE {self.key}='L1'")
        assert call(self.nx, self.response()) == (1, "已核验，更新单头 1，分录 1", 0)
        assert sorted(r[0] for r in self.nx.execute(f"SELECT kdEntryID FROM dbo.{self.d}")) == [801, 802]
        PASS["applied"] += 1
        self.reset(True)
        fields = self.response()
        self.nx.execute(f"UPDATE dbo.{self.d} SET kdEntryID=888 WHERE {self.key}='L1'")
        self.reject("old entry conflict", fields, 51208)
        self.reset()
        fields = self.response()
        cols = org_storage.COLUMNS.split(",")
        values = {"line_no": "9", "entry_id": "808", "source_entry_key": "'L9'", "org_code": "'02'"}
        self.jev.execute(
            "INSERT dbo.JEV_OrgIdentity ("
            + org_storage.COLUMNS
            + ") SELECT "
            + ",".join(values.get(c, c) for c in cols)
            + " FROM dbo.JEV_OrgIdentity WHERE line_no=0"
        )
        self.reject("mixed extra line", fields, 51205)
        self.reset()
        self.reject("no receipt", self.response(project=False), 51205)
        fields = self.response()
        before = self.snapshot()
        with closing(connect(NX)) as other:
            other.execute("SET LOCK_TIMEOUT 200")
            self.nx.execute(f"BEGIN TRAN; UPDATE dbo.{self.h} SET kdStatus=kdStatus")
            try:
                flag, msg, tx = call(other, fields)
                assert (flag, tx) == (0, 0) and msg.startswith("1222 "), msg
            finally:
                self.nx.execute("ROLLBACK")
        assert self.snapshot() == before
        PASS["lock_timeout"] += 1
        self.nx.execute("BEGIN TRAN")
        try:
            flag, msg, tx = call(self.nx, fields)
            assert flag == 0 and tx == 1 and self.snapshot() == before
        finally:
            self.nx.execute("ROLLBACK")
        PASS["outer_tx_rejected"] += 1
        self.check_snapshot()


def main():
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    print("SQL sha256", hashlib.sha256(SQL_PATH.read_bytes()).hexdigest())
    with closing(connect("master")) as admin:
        created = []
        print(admin.execute("SELECT @@VERSION").fetchval(), NX, JEV, flush=True)
        try:
            for name in (NX, JEV):
                admin.execute(f"CREATE DATABASE [{name}] COLLATE Chinese_PRC_CI_AS")
                created.append(name)
            for level in (100, 110):
                for name in created:
                    admin.execute(f"ALTER DATABASE [{name}] SET COMPATIBILITY_LEVEL={level}")
                    assert (
                        admin.execute(
                            "SELECT compatibility_level FROM sys.databases WHERE name=?", name
                        ).fetchval()
                        == level
                    )
                with closing(connect(NX)) as nx, closing(connect(JEV)) as jev:
                    if level == 100:
                        provision(nx, jev)
                    for config in (DISABLED, ROUTES + "," + ROUTES):
                        install(nx, config)
                        doc = Document(nx, jev, 112)
                        doc.reset()
                        doc.reject("missing or duplicate authorization", doc.response(), 51203)
                    install(nx, ROUTES)
                    for rt in (112, 181):
                        before = PASS.copy()
                        Document(nx, jev, rt).run()
                        print(level, rt, dict(PASS - before), flush=True)
            print("PASS", dict(PASS), sum(PASS.values()), flush=True)

        finally:
            for name in reversed(created):
                assert name in (NX, JEV) and name.endswith(SUFFIX)
                admin.execute(f"DROP DATABASE [{name}]")
                assert admin.execute("SELECT DB_ID(?)", name).fetchval() is None
                print("removed", name, flush=True)


if __name__ == "__main__":
    main()
