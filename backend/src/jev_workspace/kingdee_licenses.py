"""Read only the account's purchase list. It is not an operation permission list."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

PATH = '/Kingdee.BOS.WebApi.ServicesStub.LicService.GetLicenseItems.common.kdsvc'
LIMIT = 4_194_304
TTL = timedelta(hours=24)


def normalize(rows):
    if not isinstance(rows, list) or not 0 < len(rows) <= 5000:
        raise ValueError('许可明细为空或过大')
    items = []
    for row in rows:
        if not isinstance(row, dict) or row.get('Type') not in ('Group', 'SubSystem', 'Feature'):
            raise ValueError('无法识别许可类别')
        if type(row.get('Isbought')) is not bool or type(row.get('Quantity')) is not int:
            raise ValueError('购买状态或数量无效')
        if any(not isinstance(row.get(k), str) or len(row[k]) > 128 or
               (k != 'ParentId' and not row[k].strip()) for k in ('Id', 'ParentId', 'Name')):
            raise ValueError('许可标识或名称无效')
        items.append({key: row[key] for key in ('Id', 'ParentId', 'Name', 'Type', 'Quantity', 'Isbought')})
    if not any(i['Type'] != 'Group' for i in items):
        raise ValueError('未返回子系统或功能项')
    return items


def fetch(client, session):
    result = client._post(PATH, {}, session, no_redirects=True, max_response_bytes=LIMIT)
    if not isinstance(result, dict) or result.get('Successful') is not True or result.get('ErrorCode') != 0:
        raise ValueError('金蝶未确认许可读取成功')
    return normalize(result.get('Result'))


def restore(folder: Path, scope, report):
    """Restore purchase evidence, not a grant. Never renew its age by importing it."""
    if (set(report) != {'schema', 'scope', 'source', 'checked_at', 'items'}
            or report['schema'] != 1 or report['source'] != 'kingdee.license-items'
            or report['scope'] != scope):
        raise ValueError('请选择从当前目标连接和账套下载的许可清单')
    items = normalize(report['items'])
    if items != report['items']:
        raise ValueError('许可明细包含非标准字段')
    checked = datetime.fromisoformat(report['checked_at'])
    if checked.tzinfo is None or not checked <= datetime.now(timezone.utc) < checked + TTL:
        raise ValueError('清单时间无效或已超过 24 小时，请重新读取金蝶许可')
    try:
        _, previous, stamp = load(folder, scope)
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        previous, stamp = [], ''
    if stamp and (datetime.fromisoformat(stamp) > checked or
                  (datetime.fromisoformat(stamp) == checked and previous != items)):
        raise ValueError('本机已有更新或同一时间不同内容的清单，请重新读取')
    save(folder, scope, items, checked_at=report['checked_at'])
    return dict(count=len(items), checked_at=report['checked_at'])


def save(folder: Path, scope, items, *, checked_at=None):
    folder.mkdir(exist_ok=True, parents=True)
    checked = checked_at or datetime.now(timezone.utc).isoformat()
    raw = json.dumps(dict(scope=scope, checked_at=checked, items=items), ensure_ascii=False).encode()
    if len(raw) > LIMIT:
        raise ValueError('许可明细过大')
    temp = NamedTemporaryFile(dir=folder, delete=False)
    path = Path(temp.name)
    try:
        with temp:
            temp.write(raw)
        path.replace(folder / (scope + '.licenses.json'))
    finally:
        path.unlink(missing_ok=True)
    return checked


def load(folder: Path, scope):
    path = folder / (scope + '.licenses.json')
    if not path.is_file():
        return {}, [], ''
    if path.stat().st_size > LIMIT:
        raise ValueError('许可明细过大')
    data = json.loads(path.read_text('utf8'))
    checked = datetime.fromisoformat(data['checked_at'])
    if data['scope'] != scope or not checked <= datetime.now(timezone.utc) < checked + TTL:
        raise ValueError('许可已过期或不属于该账套')
    items = normalize(data['items'])
    # Same purchase can occur under multiple parents. Never total quantities,
    # infer a denial from absence, match a group, or alias two different IDs.
    groups = {}
    for item in items:
        if item['Type'] != 'Group':
            groups.setdefault(item['Name'], set()).add((item['Id'], item['Type'], item['Isbought']))
    modules = {name: 'granted' if next(iter(values))[2] else 'denied'
               for name, values in groups.items() if len(values) == 1}
    return modules, items, data['checked_at']
