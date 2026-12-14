"""Stage a new private SQLite snapshot with two unpublished count-result tasks.

Run offline with backend/src on PYTHONPATH. No source or target connections are
opened. Pass the existing stock task ID only to reuse its verified bindings.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from pathlib import Path
import sqlite3

from jev_workspace.core.integrations.stock_count_tasks import count_result_drafts
from jev_workspace.core.services.kingdee import KingdeeService


def stage(source: Path, output: Path, binding_task: str, organization: str, template_id: int):
    service = KingdeeService.in_memory()
    store = service.store._connection
    with closing(sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.backup(store)
    repo = service.configurations
    published = repo.list()
    previous = {row['id']: row for row in repo.list_drafts()}
    base = repo.get(binding_task)
    if not base or base['target_system'] != 'kingdee' or not base['target_profile_id']:
        raise ValueError('请指定已绑定金蝶连接的正式任务。')
    if any(row['target_type'] in {'stock_gain', 'stock_loss'} for row in previous.values()):
        raise ValueError('已有盘盈或盘亏任务，未覆盖任何任务。')
    drafts = count_result_drafts(source_id=base['source_id'], database=base['source_database'],
                                 target_profile_id=base['target_profile_id'], account_id=base['target_account'],
                                 organization=organization, template_id=template_id)
    for cfg in drafts:
        new = repo.save_draft(cfg.to_dict(), create=True)
        if new['published_version'] is not None or new['enabled'] or repo.get(cfg.id):
            raise RuntimeError('盘点任务必须为未发布草稿。')
    if repo.list() != published or any(repo.get_draft(k) != v for k, v in previous.items()):
        raise RuntimeError('原任务发生变化，不生成输出。')
    # Exclusive creation prevents a mistaken output path from replacing a user DB.
    output.touch(exist_ok=False)
    with closing(sqlite3.connect(output)) as target:
        store.backup(target)
        if target.execute('PRAGMA integrity_check').fetchone() != ('ok',):
            raise RuntimeError('候选快照完整性检查失败。')
    return [cfg.id for cfg in drafts]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--binding-task', required=True)
    parser.add_argument('--organization', required=True)
    parser.add_argument('--template-id', type=int, required=True)
    print(stage(**vars(parser.parse_args())))
