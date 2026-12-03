"""Verified core/selected-target/configuration pairs; no implicit restore or deletion."""
import base64
import json
import os
import re
from contextlib import closing
from copy import deepcopy
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from .. import data_management as dm
from ..core.kingdee.source_reader import protect_secret
from ..security import IdentityStore
from ..settings_api import configuration_lock, read_config
from ..storage_external import connect_external
from .activity import activity
from .repository import CollectionConflict
from .resources import Resources

FORMAT = 'jev-collection-target-pair-v1'
PAIR_FILE = 'collection-target-pair.json'
ENVELOPE = 'collection-target-config.dpapi'
ID_PATTERN = r'\d{8}T\d{6}Z-[a-f0-9]{8}'


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def target_bindings(state, identifiers):
    result = {}
    for identifier in identifiers:
        item = state.get('targets', {}).get(identifier)
        if item is None:
            raise ValueError('备份目标不存在，请重新保存范围。')
        result[identifier] = digest(item)
    return result


def require_binding(state, plan):
    if not plan['definition']['target_ids']:
        raise ValueError('请先选择至少一个采集目标并保存备份范围。')
    if target_bindings(state, plan['definition']['target_ids']) != plan['target_bindings']:
        raise CollectionConflict('备份目标连接或凭据已变化，请重新保存范围并启用；未切换到其他目标。')


def _core_identity(store, saved, root):
    engine = saved.get('JEV_STORAGE_ENGINE', 'sqlite')
    if engine != store.engine:
        raise ValueError('运行核心库与主机配置不一致，请先完成重启与核对。')
    if engine == 'sqlite':
        if Path(store.path).resolve() != dm.safe_path(root, 'sqlite.db') or not Path(store.path).is_file():
            raise ValueError('当前仓储不是该安装的核心库，不能建立配对备份。')
        return {'engine': engine, 'database': 'sqlite.db'}
    if saved.get('JEV_STORAGE_TARGET') != engine:
        raise ValueError('核心库配置尚未完成切换。')
    sql = "SELECT CAST(SERVERPROPERTY('ServerName') AS nvarchar(128)),DB_NAME()" if engine == 'mssql' else 'SELECT @@server_uuid,DATABASE()'
    with store._lock, closing(store._connection.cursor()) as cursor:
        cursor.execute(sql)
        row = cursor.fetchone()
        actual = (row[0], row[1])
    with closing(connect_external(saved)) as db, closing(db.cursor()) as cursor:
        cursor.execute(sql)
        configured = tuple(cursor.fetchone())
    # Both sessions resolve the requested database to its server-native name.
    # MySQL on Windows may canonicalize database names to lowercase.
    if configured != actual or not actual[0] or not actual[1]:
        raise ValueError('配置指向的数据库与当前核心仓储不是同一实例和库，拒绝备份漂移。')
    return {'engine': engine, 'database': actual[1]}


def _component(root, result, *, role, engine, database, target_id=None):
    dm.verify_backup(root, result['id'])
    manifest = dm.safe_path(root, 'backups/' + result['id'] + '/manifest.json')
    return {'id': result['id'], 'role': role, 'engine': engine, 'database': database,
            'target_id': target_id, 'manifest_sha256': dm.digest(manifest)}


def create_pair(store, root, expected_revision, plan, *, reason):
    if os.name != 'nt':
        raise ValueError('当前平台尚无安全配置封套提供者；不能启用配对备份，不会明文落盘。')
    root = Path(root).resolve()
    for name in ('.auth/identity.json', '.auth/identity.lock', '.jev-settings.lock', 'jev.env'):
        dm.safe_path(root, name)
    with activity.maintenance(), IdentityStore(root).lock(), configuration_lock(root / 'jev.env'), dm.data_lock(root):
        resources = Resources(store)
        state = resources.read()
        if state['revision'] != expected_revision or state.get('backup_policy') != plan:
            raise CollectionConflict('备份配置已变化，请刷新后重新确认。')
        require_binding(state, plan)
        identity_store = IdentityStore(root)
        if not identity_store.read():
            raise ValueError('账户身份未初始化，不能创建可恢复的配对备份。')
        identity = identity_store.path.read_bytes()
        raw, saved = read_config(root / 'jev.env')
        core = _core_identity(store, saved, root)
        # Locks above freeze collection writes/config, not unrelated modules or external writers.
        components = []
        result = (dm._backup(root, False, reason, only_files=('sqlite.db',)) if core['engine'] == 'sqlite'
                  else dm._external_backup(root, saved, reason))
        components.append(_component(root, result, role='core', **core))
        pair_id = result['id']
        for target_id in plan['definition']['target_ids']:
            target = resources.target_store(root, target_id, state=state)
            if target.engine == 'sqlite':
                target_result = dm._backup(root, False, reason + '-target', only_files=(target.database + '.db',), collection_database=target.database)
            else:
                config = target.config | {'JEV_STORAGE_ENGINE': target.engine,
                    'JEV_STORAGE_BACKUP_TOOL': saved.get('JEV_STORAGE_BACKUP_TOOL', '')}
                target_result = dm._external_backup(root, config, reason + '-target')
            components.append(_component(root, target_result, role='target', engine=target.engine,
                                         database=target.database, target_id=target_id))
        if resources.read() != state or read_config(root / 'jev.env')[0] != raw or identity_store.path.read_bytes() != identity:
            raise CollectionConflict('备份期间配置或身份发生变化，单库文件保留，但本次不算配对成功。')
        paired = {'format': FORMAT, 'id': pair_id, 'created_at': datetime.now(UTC).isoformat(),
                  'components': components, 'collection_revision': state['revision'],
                  'collection_state_sha256': digest(state), 'policy_revision': plan['revision'],
                  'target_bindings': deepcopy(plan['target_bindings']), 'identity_included': True,
                  'configuration_file': ENVELOPE, 'consistency': 'collection-quiesced-per-database-online-snapshots',
                  'other_modules_quiesced': False, 'external_writers_quiesced': False,
                  'restore_scope': 'same-installation-and-DPAPI-account', 'automatic_restore': False}
        payload = {'pair': paired, 'jev.env': base64.b64encode(raw).decode(),
                   '.auth/identity.json': base64.b64encode(identity).decode()}
        encrypted = protect_secret(json.dumps(payload, ensure_ascii=False, sort_keys=True))
        folder = dm.safe_path(root, 'backups/' + pair_id)
        dm.safe_path(root, 'backups/' + pair_id + '/' + ENVELOPE).write_text(encrypted, encoding='ascii')
        manifest = paired | {'configuration_sha256': dm.digest(folder / ENVELOPE)}
        temporary = dm.safe_path(root, 'backups/' + pair_id + '/.collection-pair.pending')
        temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temporary, dm.safe_path(root, 'backups/' + pair_id + '/' + PAIR_FILE))
        return verify_pair(root, pair_id)


def _small_json(path, maximum=4 * 1024 * 1024):
    if not path.is_file() or path.stat().st_size > maximum:
        raise ValueError('配对清单缺失或超限。')
    return json.loads(path.read_text('utf-8'))


def verify_pair(root, identifier):
    if not isinstance(identifier, str) or not re.fullmatch(ID_PATTERN, identifier):
        raise ValueError('配对备份编号无效。')
    root = Path(root).resolve()
    base = 'backups/' + identifier + '/'
    try:
        manifest = _small_json(dm.safe_path(root, base + PAIR_FILE))
        if manifest.get('format') != FORMAT or manifest.get('id') != identifier or manifest.get('configuration_file') != ENVELOPE:
            raise ValueError('配对清单合同无效。')
        encrypted = dm.safe_path(root, base + ENVELOPE)
        if encrypted.stat().st_size > 4 * 1024 * 1024 or dm.digest(encrypted) != manifest['configuration_sha256']:
            raise ValueError('配置身份封套校验失败。')
        payload = json.loads(protect_secret(encrypted.read_text('ascii'), decrypt=True))
        paired = {k: v for k, v in manifest.items() if k != 'configuration_sha256'}
        if payload['pair'] != paired or not base64.b64decode(payload['.auth/identity.json'], validate=True):
            raise ValueError('配对清单与身份封套不匹配。')
        base64.b64decode(payload['jev.env'], validate=True)
        components = paired['components']
        if not 2 <= len(components) <= 21 or components[0]['role'] != 'core' or components[0]['id'] != identifier:
            raise ValueError('备份组件不完整。')
        if len({v['id'] for v in components}) != len(components):
            raise ValueError('备份组件重复。')
        targets = components[1:]
        if any(v['role'] != 'target' for v in targets) or {v['target_id'] for v in targets} != set(paired['target_bindings']):
            raise ValueError('备份目标范围不完整。')
        for item in components:
            dm.verify_backup(root, item['id'])
            path = dm.safe_path(root, 'backups/' + item['id'] + '/manifest.json')
            if dm.digest(path) != item['manifest_sha256']:
                raise ValueError('备份组件清单已变化。')
        return {'id': identifier, 'verified': True, 'components': components,
                'identity_included': True, 'core_included': True,
                'pair_manifest': base + PAIR_FILE, 'created_at': paired['created_at'],
                'consistency': paired['consistency'], 'other_modules_quiesced': False,
                'external_writers_quiesced': False, 'automatic_restore': False}
    except Exception:  # noqa: BLE001 - files and encrypted input must not disclose secrets
        raise ValueError('整组备份校验失败；请检查组件文件、配对清单和原系统账户，未恢复任何数据。') from None
