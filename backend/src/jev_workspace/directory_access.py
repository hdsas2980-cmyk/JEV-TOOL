"""Connection-scoped directory maintenance, never part of the dispatch client."""

from __future__ import annotations

from fastapi import HTTPException

from . import kingdee_licenses
from .core.integrations.kingdee.client import KingdeeClientError, KingdeeConnection
from .core.integrations.kingdee.inspection import KingdeeInspection
from .object_directory import inspect_form, scope_id

PREFIX = "integration-directory-admin:"


def forget(service, identifier):
    service.store.delete_setting(PREFIX + identifier)


def maintain(service, root, payload):
    from .connection_management import check_revision, current

    def snapshot():
        profile = current(service, "target", payload.profile_id)
        check_revision(profile, payload.expected_revision, required=True)
        return profile

    with service._dispatch_lock:
        profile = snapshot()
        scope = scope_id(profile)
        if payload.action == "import":
            if (
                not payload.report
                or payload.report.get("source") != "kingdee.license-items"
            ):
                raise HTTPException(422, "请导入当前连接下载的金蝶许可清单。")
            try:
                return kingdee_licenses.restore(
                    root / "kingdee-directory", scope, payload.report
                )
            except (ValueError, TypeError, KeyError, RecursionError) as exc:
                reason = (
                    str(exc)
                    if isinstance(exc, ValueError)
                    and str(exc).startswith(("请选择", "购买", "许可", "清单", "本机"))
                    else "请检查文件格式和读取时间"
                )
                raise HTTPException(422, "许可清单未导入：" + reason + "。") from None
            except OSError:
                raise HTTPException(500, "许可清单未保存，请检查数据目录。") from None
    # No remote calls under the task writer lock. Recheck the connection before storing.
    client, session = _login(service, profile)
    label = "连接账号"
    try:
        rows = kingdee_licenses.fetch(client, session)
    except KingdeeClientError as exc:
        reason = (
            "没有许可清单读取权限，请核对账号权限。"
            if exc.http_status in (401, 403)
            else "未能访问许可接口，请确认金蝶服务版本和网络。"
        )
        raise HTTPException(502, label + reason + "未替换原清单。") from None
    except (ValueError, TypeError, RecursionError):
        raise HTTPException(
            502,
            label
            + "登录成功，但金蝶未返回有效的许可清单。请核对连接账号权限或导入当前连接的许可清单。",
        ) from None
    with service._dispatch_lock:
        snapshot()
        try:
            checked = kingdee_licenses.save(root / "kingdee-directory", scope, rows)
        except (ValueError, OSError):
            raise HTTPException(
                500,
                "读取成功，但本机未能保存许可清单。请检查数据目录权限和磁盘空间。",
            ) from None
    return {"checked_at": checked, "identity_source": "connection", "count": len(rows)}


def _login(service, profile):
    label = "连接账号"
    username = profile["username"]
    try:
        secret = service.targets._protect(profile["password_encrypted"], decrypt=True)
        if not secret:
            raise ValueError()
    except Exception:  # noqa: BLE001 - never expose credential provider diagnostics
        raise HTTPException(
            422, f"本机无法读取{label}密码，请重新填写并保存。"
        ) from None
    try:
        client = service.targets._client(
            connection=KingdeeConnection(
                base_url=profile["base_url"],
                account_id=profile["account_id"],
                username=username,
                password=secret,
                timeout=12,
            )
        )
        session = client.login()
    except KingdeeClientError as exc:
        reason = (
            "请核对账号、密码和账套。"
            if exc.code == "kingdee_auth_failed"
            else "请检查金蝶服务地址、网络和登录服务。"
        )
        raise HTTPException(502, label + "登录失败，未修改配置。" + reason) from None
    except Exception:  # noqa: BLE001 - never expose credential provider diagnostics
        raise HTTPException(
            502, label + "连接失败，未修改配置。请核对网络和金蝶服务地址。"
        ) from None
    return client, session


def inspect_directory_form(service, identifier, scope, form_id):
    """Task picker and connection editor share the same read-only credential policy."""
    from .connection_management import current

    with service._dispatch_lock:
        profile = current(service, "target", identifier)
        if scope_id(profile) != scope:
            raise HTTPException(409, "连接已变更，请刷新目录。")
    client, _ = _login(service, profile)
    info = _read_form(client, form_id, "连接账号")
    with service._dispatch_lock:
        if current(service, "target", identifier) != profile:
            raise HTTPException(409, "连接已变更，请刷新目录。")
    return dict(info, identity_source="connection", write_verified=False)


def _read_form(client, form_id, label):
    try:
        return inspect_form(KingdeeInspection(client), form_id)
    except KingdeeClientError as exc:
        reason = {
            "kingdee_auth_failed": "请核对元数据读取权限。",
            "kingdee_network_error": "无法连接金蝶，请检查服务和网络。",
            "kingdee_response_too_large": "元数据超过读取上限。",
            "kingdee_invalid_response": "返回的对象或实体结构不匹配。",
        }.get(exc.code, "请在该账套核对表单标识和读取权限。")
        raise HTTPException(502, f"{label}读取 {form_id} 失败：{reason}") from None
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise HTTPException(
            502, f"{form_id} 元数据无法解析，请核对表单的字段和实体结构。"
        ) from None
