"""Read-only supply-chain audit through the local JEV management API.

No target data, example values, credentials or raw metadata are written. Offline
Save examples are structure references, not evidence of target write access.
"""

import argparse
import getpass
import json
import time
from pathlib import Path

import httpx


def save_paths(node, stem="Model"):
    if isinstance(node, dict) and node:
        for key, value in node.items():
            yield from save_paths(value, f"{stem}.{key}")
    elif isinstance(node, list) and node:
        for value in node:
            yield from save_paths(value, stem + "[]")
    else:
        yield stem.casefold()


def examples(tree):
    records = {}
    for row in tree["apis"]:
        if row["operateNumber"] != "Save" or not row.get("requestJson"):
            continue
        try:
            model = json.loads(row["requestJson"])["Model"]
        except (TypeError, ValueError, KeyError):
            continue
        if isinstance(model, dict) and model:
            records.setdefault(row["businessObjFormId"].casefold(), []).append(
                set(save_paths(model))
            )
    return {key: variants[0] for key, variants in records.items() if len(variants) == 1}


def summarize(info, paths):
    fields = info["fields"]
    available = {(f["path"] or "").casefold() for f in fields if f["mapping_supported"]}
    return {
        "raw_fields": info["raw_fields"],
        "projected": len(fields),
        "form_required": sum(f["metadata_required"] is True for f in fields),
        "digest": info["digest"],
        "inspected_at": info["inspected_at"],
        "sample_paths": len(paths) if paths else None,
        "matched_paths": len(available & paths) if paths else None,
        "write_verified": False,
    }


def audit(client, profile_id, samples, module=None):
    profiles = client.get("/v1/integration/targets").raise_for_status().json()["items"]
    (profile,) = [x for x in profiles if x["id"] == profile_id]
    url = "/v1/integration/target-directory"
    params = {
        "profile_id": profile_id,
        "account_id": profile["account_id"],
        "purpose": "inspect",
    }
    catalog = client.get(url, params=params).raise_for_status().json()
    forms = [
        x
        for x in catalog["items"]
        if x["operation"] == "Save" and (not module or x["module"] == module)
    ]
    if not forms:
        raise ValueError("未找到可核对的对象，请确认连接、模块和购买清单有效期。")
    for item in forms:
        form = item["form_id"]
        row = {"form_id": form, "module": item["module"], "name": item["label"]}
        response = client.get(
            url, params={**params, "scope": catalog["scope"], "form_id": form}
        )
        if response.status_code in (401, 403):
            response.raise_for_status()
        if response.status_code != 200:
            row["error"] = response.status_code
        else:
            info = response.json()
            if info["form_id"] != form or info["write_verified"] is not False:
                raise ValueError("核对结果与对象或操作范围不符。")
            row.update(summarize(info, samples.get(form.casefold())))
        yield row
        time.sleep(0.6)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--profile-id", required=True)
    parser.add_argument("--module")
    parser.add_argument("--tree", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    samples = (
        examples(json.loads(args.tree.read_text("utf-8-sig"))) if args.tree else {}
    )
    with httpx.Client(
        base_url=f"http://127.0.0.1:{args.port}", trust_env=False, timeout=45
    ) as client:
        login = client.post(
            "/v1/workspace/login",
            json={
                "username": input("JEV 用户名: "),
                "password": getpass.getpass("JEV 密码: "),
            },
        )
        client.headers["Authorization"] = (
            "Bearer " + login.raise_for_status().json()["access_token"]
        )
        failures = 0
        with args.output.open("x", encoding="utf8") as out:
            for row in audit(client, args.profile_id, samples, args.module):
                print(json.dumps(row, ensure_ascii=False), file=out, flush=True)
                failures += int("error" in row)
    return int(failures > 0)


if __name__ == "__main__":
    raise SystemExit(main())
