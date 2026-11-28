"""Validate G6-3 and the real integration task list against a running isolated EXE."""
from __future__ import annotations

import argparse
import json
import sqlite3
import time
from pathlib import Path

import httpx


def require_ok(response: httpx.Response) -> dict:
    response.raise_for_status()
    return response.json()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--runtime-root", type=Path, required=True)
    parser.add_argument("--expected-inventory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    expected = json.loads(args.expected_inventory.read_text(encoding="utf-8"))
    expected_by_id = {item["id"]: item for item in expected["items"]}
    sandbox = args.runtime_root / "gateway" / "sandbox"
    sandbox.mkdir(parents=True, exist_ok=True)
    database_name = "g6-3-runtime-acceptance.db"
    database_path = sandbox / database_name
    if database_path.exists():
        raise SystemExit(f"Refusing to overwrite acceptance database: {database_path}")
    with sqlite3.connect(database_path) as database:
        database.executescript(
            "CREATE TABLE calls(id INTEGER PRIMARY KEY, name TEXT NOT NULL);"
            "INSERT INTO calls VALUES(1,'first'),(2,'second');"
        )

    suffix = str(int(time.time()))[-8:]
    with httpx.Client(base_url=args.base_url, timeout=20, trust_env=False) as client:
        session = require_ok(client.get("/v1/workspace/session"))
        if not session.get("authenticated"):
            raise AssertionError("Acceptance candidate must use isolated development auto-login.")
        client.headers["X-JEV-CSRF"] = session["csrf_token"]

        status = require_ok(client.get("/v1/workspace/status"))
        assert status["ready"] is True
        tasks = require_ok(client.get("/v1/integration/tasks"))
        assert tasks["total"] == expected["count"] == len(tasks["items"])
        actual_by_id = {item["id"]: item for item in tasks["items"]}
        assert set(actual_by_id) == set(expected_by_id)
        task_projection = []
        for task_id, item in actual_by_id.items():
            source = expected_by_id[task_id]
            assert item["name"] == source["name"]
            assert item["status"] == source["status"]
            assert item["version"] == source["version"]
            assert item["source_entities"] and item["target_type"] and item["target_actions"]
            task_projection.append({
                "id": task_id,
                "name": item["name"],
                "source_entities": [entry["name"] for entry in item["source_entities"]],
                "target_type": item["target_type"],
                "target_actions": item["target_actions"],
                "status": item["status"],
                "version": item["version"],
            })

        workspace = require_ok(client.get("/v1/gateway/workspace"))
        capabilities = workspace["capabilities"]
        assert capabilities["access_policy"] is True
        assert capabilities["rate_limit_scope"] == "single_process"
        assert capabilities["rate_limit_restart"] == "reset"
        policy = require_ok(client.put("/v1/gateway/access-policy", json={
            "enabled": True,
            "allow_cidrs": ["127.0.0.1/32"],
            "deny_cidrs": ["203.0.113.0/24"],
            "version": workspace["access_policy"]["version"],
        }))
        assert policy["allow_cidrs"] == ["127.0.0.1/32"]

        source = require_ok(client.post("/v1/gateway/config/sources", json={
            "name": f"G6-3 runtime {suffix}",
            "driver": "sqlite",
            "database": database_name,
        }))
        endpoint = require_ok(client.post("/v1/gateway/config/endpoints", json={
            "name": f"G6-3 limited endpoint {suffix}",
            "path": f"g6-3/limit-{suffix}",
            "source_id": source["id"],
            "sql": "SELECT id, name FROM calls ORDER BY id",
            "private": True,
        }))
        require_ok(client.post(f"/v1/gateway/endpoints/{endpoint['id']}/state", json={
            "enabled": True, "version": endpoint["version"]
        }))
        application = require_ok(client.post("/v1/gateway/config/apps", json={
            "name": f"G6-3 limited caller {suffix}",
            "groups": ["default"],
            "rate_limit_per_minute": 60,
            "rate_limit_burst": 2,
        }))
        call_path = f"/g/g6-3/limit-{suffix}"
        forged = client.get(call_path, headers={
            "Authorization": "Bearer invalid.invalid",
            "X-Forwarded-For": "198.51.100.10",
            "Forwarded": "for=198.51.100.10",
        })
        assert forged.status_code == 401
        authorization = {"Authorization": "Bearer " + application["credential"]}
        first = client.get(call_path, headers=authorization)
        second = client.get(call_path, headers=authorization)
        limited = client.get(call_path, headers=authorization)
        assert first.status_code == second.status_code == 200
        assert limited.status_code == 429
        assert int(limited.headers["Retry-After"]) >= 1
        assert first.json()["row_count"] == 2

        exported = require_ok(client.get("/v1/gateway/export"))
        serialized_export = json.dumps(exported, ensure_ascii=False)
        assert set(exported) == {"format", "endpoints", "note"}
        assert "访问策略由JEV完整数据库备份覆盖" in exported["note"]
        assert application["credential"] not in serialized_export
        assert "203.0.113.0/24" not in serialized_export

        logs = require_ok(client.get("/v1/gateway/logs", params={"scope": "http"}))
        recent = [row for row in logs["items"] if row["endpoint"] == f"g6-3/limit-{suffix}"]
        assert {row["status"] for row in recent} >= {200, 401, 429}
        result = {
            "base_url": args.base_url,
            "core_ready": True,
            "integration_tasks": {
                "expected": expected["count"],
                "actual": tasks["total"],
                "required_fields_verified": True,
                "items": sorted(task_projection, key=lambda item: item["id"]),
            },
            "g6_3": {
                "policy": policy,
                "capabilities": {
                    "access_policy": capabilities["access_policy"],
                    "rate_limit_scope": capabilities["rate_limit_scope"],
                    "rate_limit_restart": capabilities["rate_limit_restart"],
                },
                "forwarded_headers_ignored": True,
                "rate_limit_statuses": [first.status_code, second.status_code, limited.status_code],
                "retry_after": limited.headers["Retry-After"],
                "http_log_statuses": sorted({row["status"] for row in recent}),
                "export_boundary_verified": True,
                "created_ids": {
                    "source": source["id"],
                    "endpoint": endpoint["id"],
                    "application": application["id"],
                },
            },
        }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "passed": True,
        "tasks": result["integration_tasks"]["actual"],
        "rate_limit_statuses": result["g6_3"]["rate_limit_statuses"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
