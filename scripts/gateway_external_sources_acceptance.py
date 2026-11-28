"""Real isolated SQL Server/MySQL gateway source acceptance."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from jev_workspace.config import Settings
from jev_workspace.gateway.models import EndpointInput, PreviewInput, SourceInput
from jev_workspace.gateway.service import GatewayService


def required(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        raise RuntimeError(f"missing acceptance input: {name}")
    return value


def run_engine(base: Path, engine: str, database: str, password: str) -> dict:
    root = base / engine
    root.mkdir(parents=True)
    service = GatewayService(
        Settings(
            root=root,
            host="127.0.0.1",
            deployment_profile="development",
            gateway_enabled=True,
            gateway_allow_writes=True,
        )
    )
    try:
        source = service.save_source(SourceInput(
            name=engine + " isolated readonly",
            driver="sqlserver" if engine == "mssql" else "mysql",
            host="127.0.0.1",
            port=14333 if engine == "mssql" else 3306,
            database=database,
            username="jev_gateway_reader",
            password=password,
            tls_ca=(r"D:\mysql\JEV-MySQL80\tls\ca.pem" if engine == "mysql" else ""),
            allow_writes=False,
        ))
        saved = service.store.get("sources", source["id"])
        connection = service.runner.test(saved)
        catalog = service.runner.catalog(saved, query="gateway_acceptance")
        table = next(item for item in catalog if item["name"] == "gateway_acceptance")
        key = f'{table["schema"]}.{table["name"]}'
        columns = service.runner.catalog(saved, table=key)
        quoted = "[dbo].[gateway_acceptance]" if engine == "mssql" else "`gateway_acceptance`"
        endpoint = service.save_endpoint(EndpointInput(
            name=engine + " query",
            path=engine + "/acceptance",
            source_id=source["id"],
            sql=f"SELECT id,name,amount,work_date FROM {quoted} WHERE active=:active ORDER BY id",
            parameters=[{"name": "active", "type": "boolean"}],
            private=False,
        ))
        preview = service.preview(PreviewInput(
            endpoint=EndpointInput.model_validate({
                key: value for key, value in endpoint.items()
                if key in EndpointInput.model_fields
            }),
            values={"active": True},
        ))
        return {
            "connection": connection["connected"],
            "catalog_table_found": True,
            "catalog_columns": [item["name"] for item in columns],
            "row_count": preview["row_count"],
            "row": preview["rows"][0],
            "source_password_exposed": "password_encrypted" in source or "password" in source,
            "write_enabled": saved["allow_writes"],
        }
    finally:
        service.store.close() if hasattr(service.store, "close") else None


def main() -> None:
    base = Path(required("JEV_GATEWAY_EXTERNAL_TEST_ROOT"))
    artifact = Path(required("JEV_GATEWAY_EXTERNAL_ARTIFACT"))
    password = required("JEV_GATEWAY_EXTERNAL_PASSWORD")
    try:
        result = {
            "format": "jev-gateway-external-sources-v1",
            "engines": {
                "mssql": run_engine(base, "mssql", required("JEV_GATEWAY_MSSQL_DB"), password),
                "mysql": run_engine(base, "mysql", required("JEV_GATEWAY_MYSQL_DB"), password),
            },
        }
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False))
    finally:
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    main()
