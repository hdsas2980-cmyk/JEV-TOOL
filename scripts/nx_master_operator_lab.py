"""Operator regression: compiled shell -> authenticated TestClient -> real disposable MSSQL core + NX. Only Kingdee is a fixture.
Run with UTF-8 system Python after building frontend. Local Windows integrated login, no external targets.
"""

import os
import runpy
import sys
from contextlib import ExitStack, closing
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4

import pyodbc
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend/src"))
sys.path.append(str(ROOT / "backend/.venv/Lib/site-packages"))
for key in list(os.environ):
    if key.startswith(("JEV_", "DINGTALK_", "NX_")):
        del os.environ[key]
password = uuid4().hex + "Qa!"
os.environ.update(JEV_ADMIN_PASSWORD=password, JEV_ATTENDANCE_SCHEDULER_ENABLED="false")
from fastapi.testclient import TestClient
from jev_workspace import mssql_tls, storage_connection, target_catalog
from jev_workspace.app import create_app
from jev_workspace.config import Settings
from jev_workspace.core.integrations import initial_push, org_storage
from jev_workspace.core.integrations.kingdee import mutations
from jev_workspace.db_drivers import mssql_connect
from jev_workspace.storage_external import create_target_schema
from nx_master_batch_lab import (
    ExpressionNode,
    FieldMapping,
    KingdeeOperationResult,
    KingdeeService,
    KingdeeStore,
    Lab,
    SourceEntity,
    read_target_document,
    route,
)

OUT = ROOT / "artifacts/review/customer-20261220/ui"
OUT.mkdir(exist_ok=True, parents=True)
shell = runpy.run_path(str(ROOT / "frontend/tests/shell-browser.py"))


def main():
    with ExitStack() as stack:
        con = stack.enter_context(
            closing(
                pyodbc.connect(
                    "Driver={ODBC Driver 17 for SQL Server};Server=lpc:localhost;Database=master;Trusted_Connection=yes;",
                    autocommit=True,
                    timeout=4,
                )
            )
        )
        assert (
            con.execute("select connectionproperty('net_transport')").fetchval()
            == "Shared memory"
        )

        def create():
            name = "JevOperatorLab_" + uuid4().hex
            con.execute(f"CREATE DATABASE [{name}] COLLATE Chinese_PRC_CI_AS")

            def clean():
                con.execute(
                    f"ALTER DATABASE [{name}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE"
                )
                con.execute(f"DROP DATABASE [{name}]")

            stack.callback(clean)
            return name

        nx, core = create(), create()

        def connect(_):
            return mssql_connect(
                server="127.0.0.1",
                port=14333,
                user="",
                password="",
                database=core,
                login_timeout=4,
                timeout=10,
                charset="UTF-8",
                **mssql_tls.source_options(),
                read_only=False,
                appname="JEV operator lab",
                autocommit=False,
            )

        with closing(connect(None)) as raw:
            assert create_target_schema(raw, "mssql")["contract_ok"]
            org_storage.provision_projection(raw)
        db = stack.enter_context(
            closing(
                pyodbc.connect(
                    f"Driver={{ODBC Driver 17 for SQL Server}};Server=lpc:localhost;Database={nx};Trusted_Connection=yes;",
                    autocommit=True,
                    timeout=4,
                )
            )
        )
        q = db.execute
        for tab in ["WMWH", "KDShareMapping", "KDShareMappingD"]:
            q(f"SELECT TOP(0) * INTO dbo.[{tab}] FROM YP.dbo.[{tab}]")
        q(
            "CREATE TABLE dbo.JU_Template(TemplateID int,TemplateName nvarchar(128));INSERT dbo.JU_Template VALUES(101,N'仓库'); CREATE TABLE dbo.JU_TemplateTable(TableID int,TemplateID int,TableName nvarchar(128),TableType int);INSERT dbo.JU_TemplateTable VALUES(701,101,'WMWH',0);CREATE TABLE dbo.JU_TemplateTableField(TableID int,FieldName nvarchar(128),UniqueCheck bit,Editable bit,FieldLength int);INSERT dbo.JU_TemplateTableField VALUES(701,'whDesc',0,1,128);CREATE TABLE dbo.ORGT(orgID nvarchar(128)); INSERT dbo.ORGT VALUES('01'),('02');"
        )
        q(
            "INSERT dbo.WMWH(RecordID,whID,whDesc,whABB,ReportStatus,CreateTime) VALUES(-7,'LAB-A',N'原始仓库',N'别名',1,GETDATE())"
        )
        for sql in ["nx_master_writeback.sql"]:
            q((ROOT / "scripts/sql" / sql).read_text(encoding="utf-8-sig"))
        temp = Path(stack.enter_context(TemporaryDirectory(dir=OUT)))
        app = create_app(Settings(root=temp))
        client = stack.enter_context(TestClient(app))
        login = client.post(
            "/v1/workspace/login", json={"username": "admin", "password": password}
        )
        assert login.status_code == 200
        client.headers["X-JEV-CSRF"] = login.json()["csrf_token"]
        with patch.object(storage_connection, "connect_external", connect):
            store = KingdeeStore(
                temp / "private.db",
                engine="mssql",
                external_config={"JEV_STORAGE_TARGET": "mssql"},
            )
        svc = KingdeeService(store, client=SimpleNamespace(configured=False))
        stack.callback(svc.close)
        stack.enter_context(patch.object(app.state, "kingdee_service", svc))
        lab = Lab()
        book = lab.books["01"]
        book.put("7301", "LAB-A")
        book.records["7301"]["FName"] = "原始仓库"
        meta = book.business_info("")
        meta["Entrys"][0]["Fields"].append({"Key": "FName", "PropertyName": "FName"})
        book.business_info = lambda _: meta

        def save(*, form_id, data):
            assert data["Model"]["FID"] == 7301
            lifecycle.append("save")
            book.records["7301"]["FDocumentStatus"] = "A"
            book.calls.append(7301)
            book.records["7301"]["FName"] = data["Model"]["FName"]
            return KingdeeOperationResult("save", True, "7301", "LAB-A", {})

        book.save = save
        lifecycle = []

        def advance(name, status):
            def step(*, form_id, fid, **kw):
                assert str(fid) == "7301"
                lifecycle.append(name)
                book.records["7301"]["FDocumentStatus"] = status
                return KingdeeOperationResult(name, True, "7301", "LAB-A", {})

            return step

        book.reverse_action = advance("unaudit", "A")
        book.submit = advance("submit", "B")
        book.audit = advance("audit", "C")
        svc.targets = SimpleNamespace(
            command_binding=lambda c: route(c.target_profile_id[-2:])["binding"],
            readonly_inspection=lambda c: (book, None),
            dispatch_client=lambda c: book,
            list=lambda: [{"id": "lab-01", "name": "优品实验账套"}],
            command_document_status=lambda b, form, fid, kind, data: (
                read_target_document(book, form, kind, target_id=fid)
            ),
        )
        stack.enter_context(
            patch.object(mutations, "KingdeeInspection", lambda book: book)
        )

        def catalog(targets, c, **kw):
            return c, dict(
                account_id=c.target_account,
                profile_id=c.target_profile_id,
                code=c.target_type,
                source="Kingdee.QueryBusinessInfo",
                fields=[
                    dict(path=m.target, scope="header", mapping_supported=True)
                    for m in c.mappings
                ],
            )

        stack.enter_context(
            patch.object(target_catalog, "prepare_target_configuration", catalog)
        )
        binding = dict(server="127.0.0.1", port=14333, database=nx)
        store.put_setting(
            "source:fixture",
            dict(
                id="fixture",
                username="",
                password_encrypted="",
                tds_version="7.0",
                **binding,
            ),
        )
        config = lab.install(svc, "warehouse", actions=["Save", "Submit", "Audit"])
        config.name = "仓库资料核对"
        config.source_database = nx
        config.source_entities = [
            SourceEntity("table", "dbo", "WMWH", "", "RecordID", "LastEditTime")
        ]
        config.target_options.update(
            nx_writeback={"template_id": 101},
            source_binding=binding,
            org_routes=[route("01")],
        )
        config.mappings = [
            FieldMapping("Model." + t, ExpressionNode("field", "WMWH." + f))
            for t, f in [("FNumber", "whID"), ("FName", "whDesc")]
        ]
        config.filters = [
            ExpressionNode(
                "comparison",
                "eq",
                (ExpressionNode("field", "WMWH.RTID"), ExpressionNode("constant", 101)),
            ),
            ExpressionNode(
                "comparison",
                "ge",
                (
                    ExpressionNode("field", "WMWH.ReportStatus"),
                    ExpressionNode("constant", 1),
                ),
            ),
        ]
        q("UPDATE dbo.WMWH SET RTID=101")
        config.version = svc.configurations.save(config.to_dict())["version"]

        def check():
            return initial_push.execute(
                svc,
                config.id,
                initial_push.PushPage(version=config.version, org_code="01", limit=50),
            )

        report = check()
        print("SQL preview", report["counts"])
        assert report["counts"] == {"bind": 1}, report
        server = stack.enter_context(
            ThreadingHTTPServer(
                ("127.0.0.1", 0),
                partial(shell["QuietHandler"], directory=shell["DIST"]),
            )
        )
        Thread(target=server.serve_forever, daemon=True).start()
        stack.callback(server.shutdown)
        base = "http://127.0.0.1:" + str(server.server_port)
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(channel="msedge")
        stack.callback(browser.close)
        page = browser.new_page(viewport={"width": 1366, "height": 768}, locale="zh-CN")
        errors = []
        calls = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def api(r):
            req = r.request
            url = urlsplit(req.url)
            if url.netloc != urlsplit(base).netloc:
                errors.append("external request")
                return r.abort()
            if not url.path.startswith("/v1/"):
                return r.continue_()
            resp = client.request(
                req.method,
                url.path + ("?" + url.query if url.query else ""),
                content=req.post_data,
                headers={"Content-Type": "application/json"},
            )
            if resp.status_code != 200:
                print(url.path, resp.status_code, resp.text[:150])
            if req.method == "POST" and url.path.endswith("/initial-push"):
                mode = req.post_data_json["mode"]
                calls.append(mode)
                print(
                    mode,
                    resp.json().get("status"),
                    resp.json().get("counts"),
                    flush=True,
                )
            return r.fulfill(
                status=resp.status_code,
                body=resp.content,
                content_type="application/json",
            )

        page.route("**/*", api)
        page.set_default_timeout(8000)
        push = page.locator(".initial-push")
        btn = lambda mode: push.locator(f"[data-mode={mode}]")
        status = push.locator("[role=status]")

        def capture(name):
            page.screenshot(animations="disabled", path=str(OUT / (name + ".png")))

        def start():
            page.get_by_role("button", name="批量核对", exact=True).click()
            push.locator("[data-center]").check()
            btn("preview").click()

        def confirm(label):
            page.get_by_role("button", name=label, exact=True).click()

        def select():
            push.locator("[data-row]").check()

        try:
            page.goto(base + "/#integration/tasks")
            add_customer = page.get_by_role("button", name="补齐客户任务")
            add_customer.click()
            editor = page.locator("#task-editor-dialog")
            expect(editor).to_contain_text("客户（YP）")
            capture("customer-draft")
            editor.locator(".task-more-actions summary").click()
            editor.locator('[data-action="save-close"]').click()
            expect(editor).not_to_be_visible()
            expect(add_customer).to_have_count(0)
            saved = svc.configurations.get_draft("nx-110-customer")
            assert saved["published_version"] is None and not saved["enabled"]
            assert saved["target_type"] == "customer" and len(saved["mappings"]) == 11
            assert saved["source_entities"][0]["name"] == "SDC"
            assert saved["target_options"]["nx_writeback"] == {"template_id": 110}
            print(
                "Customer draft: MSSQL created without publishing or changing existing tasks"
            )
            start()
            select()
            btn("bind").click()
            confirm("确认绑定")
            expect(status).to_contain_text("绑定已核实 1 / 1")
            assert not book.calls and not lifecycle
            book.records["7301"]["FName"] = "来自金蝶的新名称"
            btn("preview").click()
            expect(push.locator("[data-diff]")).to_be_visible()
            push.locator("[data-abnormal]").check()
            expect(push.locator("[data-row]")).to_have_count(0)
            expect(btn("deliver")).to_be_disabled()
            push.locator("[data-diff]").click()
            capture("differences")
            page.locator(".push-diff footer [data-close]").click()
            from zipfile import ZipFile

            with page.expect_download() as dl:
                push.locator("[data-export]").click()
            dl.value.save_as(OUT / "checked.xlsx")
            with ZipFile(OUT / "checked.xlsx") as z:
                sheet = z.read("xl/worksheets/sheet1.xml").decode()
                assert all(
                    v in sheet for v in ("原始仓库", "来自金蝶的新名称", "LAB-A")
                )
            assert q("SELECT whDesc FROM dbo.WMWH").fetchval() == "原始仓库"
            assert not book.calls and not lifecycle
            book.records["7301"]["FName"] = "原始仓库"
            push.locator("footer [data-close]").click()
            page.reload()
            start()
            expect(status).to_contain_text("一致 1")
            expect(push.locator("[data-row]")).to_have_count(0)
            q("UPDATE dbo.WMWH SET whDesc=N'系统再编辑'")
            btn("preview").click()
            select()
            btn("deliver").click()
            confirm("取消")
            assert not book.calls
            # Break the local receipt path in the disposable NX database only.
            assert q("SELECT DB_NAME()").fetchval() == nx and nx.startswith(
                "JevOperatorLab_"
            )
            q("DROP PROCEDURE dbo.SP_KD_MDB_WriteBack")
            btn("deliver").click()
            confirm("确认更新金蝶")
            expect(status).to_contain_text("2812")
            expect(push.locator("[data-row]")).to_be_enabled()
            capture("missing-procedure")
            assert book.calls == [7301] and len(lifecycle) == 4
            q((ROOT / "scripts/sql/nx_master_writeback.sql").read_text())
            select()
            expect(btn("deliver")).to_be_disabled()
            expect(btn("bind")).to_have_text("补回填 NX")
            btn("bind").click()
            confirm("确认补回填 NX")
            expect(status).to_contain_text("补回填 NX已核实 1 / 1")
            capture("repaired")
            assert (
                q("select srcName from dbo.KDShareMapping").fetchval() == "系统再编辑"
            )
            print("ERP operations", lifecycle)
            assert lifecycle == ["unaudit", "save", "submit", "audit"]
            assert (
                book.calls == [7301] and book.records["7301"]["FName"] == "系统再编辑"
            )
            btn("preview").click()
            expect(status).to_contain_text("一致 1")
            assert "system" not in calls and not errors, errors
            # Repeat after a real persisted outbox command, not merely a first binding.
            book.records["7301"]["FName"] = "第二次金蝶更名"
            btn("preview").click()
            expect(push.locator("[data-diff]")).to_be_visible()
            expect(btn("deliver")).to_be_disabled()
            assert q("SELECT whDesc FROM dbo.WMWH").fetchval() == "系统再编辑"
            assert book.calls == [7301] and len(lifecycle) == 4 and not errors, errors
            print(
                "PASS task list, bind, inspect, export, cancel, missing procedure, repair, reopen, update Kingdee, recheck",
                calls,
            )
        except BaseException:
            capture("failure")
            print("ERP operations", lifecycle)
            print("UI", page.locator("body").inner_text()[-550:], errors)
            raise


if __name__ == "__main__":
    main()
