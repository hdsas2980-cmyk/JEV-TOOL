"""Generate a private read-only index from a locally supplied Kingdee API tree."""
import argparse
import json
from pathlib import Path
import re


def index(tree):
    objects = {}
    for record in tree['apis']:
        form = record['businessObjFormId']
        if record['operateNumber'] not in ('Save', 'QueryBusinessInfo') or not isinstance(form, str):
            continue
        if not re.fullmatch('[A-Za-z_][A-Za-z0-9_]{0,127}', form):
            continue
        key = (record['subSystemName'], form, record['businessObjName'])
        objects.setdefault(key, set()).add(record['operateNumber'])
    rows = [dict(module=m, form_id=f, label=n) for (m, f, n), ops in objects.items() if len(ops) == 2]
    if not rows or len({r['form_id'].casefold() for r in rows}) != len(rows):
        raise ValueError('未找到唯一的业务对象与操作对应关系')
    return rows


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tree', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    rows = index(json.loads(args.tree.read_text('utf-8-sig')))
    with args.output.open('x', encoding='utf8') as stream:
        json.dump(rows, stream, ensure_ascii=False)
    print('objects:', len(rows), 'modules:', len({r['module'] for r in rows}))
