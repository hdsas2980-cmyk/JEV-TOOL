"""Read-only release input classification; no runtime migrations on source data."""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path


def source_layout(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='_jev_storage_layout'").fetchone()
        if not exists:
            return 'legacy'
        if db.execute('SELECT version FROM _jev_storage_layout WHERE id=1').fetchone() != (1,):
            raise ValueError('未知存储布局版本。')
        has_gateway = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gateway_objects'").fetchone()
        if has_gateway:
            for row in db.execute("SELECT payload FROM gateway_objects WHERE kind='sources'"):
                if json.loads(row[0]).get('driver') == 'sqlite':
                    raise ValueError('拒绝将开发SQLite数据源带入升级候选。')
        return 'unified'


if __name__ == '__main__':
    p=argparse.ArgumentParser();p.add_argument('--database',type=Path,required=True)
    print(source_layout(p.parse_args().database))
