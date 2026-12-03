"""Admin-only, immutable audit batches in the same core DB transaction as rotation.

Archiving reduces hot account metadata; it does not delete history, change grants,
reset account versions, or restore revoked JWTs. No filesystem/database fallback.
"""
from copy import deepcopy
from datetime import UTC, datetime
import hashlib
import json
import re
from uuid import uuid4

from .principals import KEY, Principals, require_owner
from .repository import CollectionConflict

PREFIX = 'collection-principal-audit-'


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def identifier(value):
    if not isinstance(value,str) or not re.fullmatch(r'[a-f0-9]{32}',value):
        raise ValueError('授权审计归档标识无效。')
    return value


class PrincipalAudit:
    def __init__(self, store):
        self.store=store

    def preview(self, actor):
        require_owner(actor)
        state=Principals(self.store).read();rows=state['audit']
        return {'revision':state['revision'],'fingerprint':digest(state),'count':len(rows),
                'first_revision':rows[0]['revision'] if rows else None,
                'last_revision':rows[-1]['revision'] if rows else None,
                'archive_batches':state.get('archive_batches',0),
                'can_archive':any(row.get('action')!='audit_archive' for row in rows),'effect':'归档到同一核心数据库，保留全部历史；不改变账户、权限或令牌状态。'}

    def archive(self, revision, fingerprint, confirm, actor):
        require_owner(actor)
        if confirm is not True:
            raise ValueError('请预览并明确确认归档授权审计；不会删除历史。')
        before=self.store.setting(KEY)
        if (type(revision) is not int or before is None or before['revision']!=revision
                or digest(before)!=fingerprint):
            raise CollectionConflict('授权审计已变化，请重新预览后归档。')
        rows=before['audit']
        if not rows or not any(row.get("action") != "audit_archive" for row in rows):
            raise ValueError('当前没有可归档的授权审计。')
        item_id=uuid4().hex;now=datetime.now(UTC).isoformat()
        payload={'format':'jev-principal-audit-v1','id':item_id,'created_at':now,'actor':actor.username,
                 'previous':before.get('archive_head'),'count':len(rows),
                 'first_revision':rows[0]['revision'],'last_revision':rows[-1]['revision'],'records':deepcopy(rows)}
        blob=payload|{'sha256':digest(payload)}
        after=deepcopy(before);after['revision']+=1
        after.update(audit_archive_contract=1,archive_head=item_id,
                     archive_batches=before.get('archive_batches',0)+1,
                     archived_audit_count=before.get('archived_audit_count',0)+len(rows))
        after['audit']=[{'at':now,'actor':actor.username,'action':'audit_archive','principal_id':'—',
                         'revision':after['revision'],'archive_id':item_id,'record_count':len(rows),'sha256':blob['sha256']}]
        try:
            self.store.compare_and_archive_setting(KEY,before,after,PREFIX+item_id,blob)
        except ValueError:
            raise CollectionConflict('授权审计已被其他操作修改，归档未提交；请重新预览。') from None
        return {'revision':after['revision'],'archive_id':item_id,'count':len(rows),'sha256':blob['sha256'],
                'accounts_changed':False,'tokens_revoked':False,'history_deleted':False}

    def page(self, actor, *, archive_id=None, offset=0):
        require_owner(actor)
        if type(offset) is not int or offset<0:
            raise ValueError('审计页偏移无效。')
        state=Principals(self.store).read()
        if archive_id:
            item=self.store.setting(PREFIX+identifier(archive_id))
            if not item:
                raise ValueError('授权审计归档不存在。')
            payload={k:v for k,v in item.items() if k!='sha256'}
            if (payload.get('format')!='jev-principal-audit-v1' or payload.get('id')!=archive_id
                    or digest(payload)!=item.get('sha256') or not isinstance(item.get('records'),list)
                    or len(item['records'])!=item.get('count')):
                raise ValueError('授权审计归档完整性校验失败，未返回部分历史。')
            rows=item['records'];older=item['previous'];verified=True
        else:
            rows=state['audit'];older=state.get('archive_head');verified=False
        total=len(rows)
        return {'archive_id':archive_id,'revision':state['revision'],'offset':offset,'total':total,
                'items':deepcopy(list(reversed(rows))[offset:offset+50]),
                'next_offset':offset+50 if offset+50<total else None,'previous_offset':max(0,offset-50) if offset else None,
                'older_archive':older,'integrity_verified':verified,
                'archived_total':state.get('archived_audit_count',0)}
