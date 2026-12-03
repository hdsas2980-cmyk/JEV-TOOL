"""Ephemeral, bounded source-structure evidence, never a login/access token."""
from hashlib import sha256
import json
from secrets import token_urlsafe
from threading import Lock
from time import monotonic

from .activity import activity
from .catalog import adapter_identity
from .repository import CollectionConflict


class SourceConfirmations:
    def __init__(self, *, clock=monotonic):
        self.clock = clock
        self._lock = Lock()
        self._receipts = {}

    @staticmethod
    def binding(state, source):
        adapter_identity(source)
        kind, ref = (("applications", source.application_ref) if source.kind == "dingtalk.attendance"
                     else ("databases", source.connection_ref))
        item = state.get(kind, {}).get(ref)
        if not item:
            raise ValueError("来源配置不存在，请先保存来源连接。")
        value = {"source": source.model_dump(mode="json"), "revision": state["revision"],
                 "resource_revision": item["revision"], "credential_revision": item.get("credential_revision", 1)}
        return sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()

    def confirm(self, resources, source, revision, *, acknowledged):
        if not acknowledged:
            raise ValueError("请确认来源结构核对范围；数据库会只读发现元数据。")
        with activity.work("collection"):
            state = resources.read()
            if state["revision"] != revision:
                raise CollectionConflict("配置已变化，请刷新后核对来源。")
            binding = self.binding(state, source)
            if source.kind == "dingtalk.attendance":
                evidence = {"basis": "fixed_protocol", "network_used": False,
                            "message": "钉钉v1固定接口结构已确认；尚未验证应用授权或真实记录，请单独预览。"}
            elif source.kind == "database.reader":
                reader = resources.database_reader(source.connection_ref, state=state)
                metadata = reader.validate(source)
                evidence = {"basis": "database_metadata", "network_used": True,
                            "schema_fingerprint": metadata["fingerprint"], "field_count": len(source.columns),
                            "message": ("SQL结果结构与声明键已核对（包含全结果唯一性检查），未返回业务记录、未验证目标或推进水位。" if source.query is not None else "实际来源字段、唯一键与结构指纹已核对；未读取业务记录、未验证目标或推进水位。")}
            else:
                raise ValueError("该来源已退役或不受支持。")
            if self.binding(resources.read(), source) != binding:
                raise CollectionConflict("来源配置已变化，核对结果已丢弃，请重新确认。")
            with self._lock:
                now = self.clock()
                self._receipts = {k: v for k, v in self._receipts.items() if v[0] > now}
                if len(self._receipts) >= 256:
                    raise CollectionConflict("来源确认数量已达上限，请稍后重新核对。")
                token = token_urlsafe(32)
                self._receipts[token] = (now + 600, binding)
            return evidence | {"validated": True, "persisted": False, "target_verified": False,
                               "source_confirmation": token, "expires_in": 600,
                               "adapter": adapter_identity(source)}

    def verify(self, token, state, source):
        binding = self.binding(state, source)
        with self._lock:
            value = self._receipts.get(token)
            if not value or value[0] <= self.clock() or value[1] != binding:
                raise CollectionConflict("来源确认已失效，请返回来源重新核对；未保存或发布任务。")
