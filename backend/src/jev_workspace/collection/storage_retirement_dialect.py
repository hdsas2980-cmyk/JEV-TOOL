"""Native metadata/locking for explicit legacy-core maintenance, never collection targets."""
import json
import re
from contextlib import closing, contextmanager

from ..data_management import DataError, _normalized, _row_digest
from ..storage_external import core_identity
from ..storage_names import logical as logical_name, physical
from ..storage_schema import CURRENT_CREATE_ORDER, PORTABLE_TABLES, StorageDialect

TABLES = ('attendance_sync_jobs', 'attendance_people', 'attendance_records')
CURRENT = set(CURRENT_CREATE_ORDER) | {'_jev_sequence_counters'}


def rows(db, sql, params=()):
    with closing(db.cursor()) as cursor:
        cursor.execute(sql, params)
        return [tuple(row) for row in cursor.fetchall()] if cursor.description else []


def execute(db, sql, params=()):
    with closing(db.cursor()) as cursor: cursor.execute(sql, params)


def q(name, engine):
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,100}', name):
        raise DataError('维护对象标识无效。')
    return StorageDialect(engine).quote(name)


def setting(db, engine, key):
    found = rows(db, f'SELECT value_json FROM {q("kingdee_settings", engine)} WHERE name=%s', (key,))
    return json.loads(found[0][0]) if found else None


def put(db, engine, key, value):
    table = q('kingdee_settings', engine)
    if value is None:
        execute(db, f'DELETE FROM {table} WHERE name=%s', (key,)); return
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True)
    if engine == 'mysql':
        execute(db, f'INSERT INTO {table}(name,value_json) VALUES(%s,%s) ON DUPLICATE KEY UPDATE value_json=VALUES(value_json)', (key, payload))
    else:
        execute(db, f'UPDATE {table} SET value_json=%s WHERE name=%s; IF @@ROWCOUNT=0 INSERT INTO {table}(name,value_json) VALUES(%s,%s)',
                (payload, key, key, payload))


def mysql_locked_rename_version(version):
    found = re.match(r'^(\d+)\.(\d+)\.(\d+)(?:[^0-9]|$)', str(version))
    return bool(found and int(found[1]) == 8 and tuple(map(int, found.groups())) >= (8, 0, 13))


def identity(db, engine):
    result = core_identity(db, engine)
    if engine == 'mysql' and not mysql_locked_rename_version(result[2]):
        raise DataError('MySQL旧表维护仅接受8.0.13及以上的8.x/InnoDB，早期8.0不支持本维护所需的锁定重命名。')
    return result


def object_identity(db, engine, table):
    if engine == 'mssql':
        found = rows(db, 'SELECT OBJECT_ID(%s)', ('dbo.' + physical(table),))
    else:
        found = rows(db, "SELECT TABLE_ID,SPACE_TYPE FROM INFORMATION_SCHEMA.INNODB_TABLES WHERE NAME=CONCAT(DATABASE(),'/',%s)", (table,))
    if len(found) != 1 or found[0][0] is None: raise DataError('无法确认旧表物理对象身份。')
    if engine == 'mysql' and found[0][1] != 'Single':
        raise DataError('旧表位于非独立表空间，禁止推断锁定重命名能力。')
    return int(found[0][0])


def _check_org_projection(names, views, columns):
    # Old cores may have no projection. Never exempt a view by name alone.
    from ..core.integrations.org_storage import COLUMNS, PROJECTION_VIEWS

    if 'JEV_OrgIdentity' not in names and not views:
        return
    expected = {('dbo', name, sql) for name, sql in PROJECTION_VIEWS.items()}
    if ('JEV_OrgIdentity' not in names or len(views) != len(set(views))
            or set(views) != expected or columns != COLUMNS.split(',')):
        raise DataError('外部核心库存在未知视图或组织投影不完整，禁止自动退役。')


def objects(db, engine, *, stages=()):
    if engine == 'mssql':
        found = rows(db, 'SELECT SCHEMA_NAME(schema_id),name FROM sys.tables WHERE is_ms_shipped=0')
        if any(schema != 'dbo' for schema, _ in found): raise DataError('核心库包含非dbo业务表，须先人工核对。')
        names = {logical_name(name) for _, name in found}
        physical_tables = tuple(map(physical, TABLES))
        views = rows(db, "SELECT SCHEMA_NAME(schema_id),name,OBJECT_DEFINITION(object_id) FROM sys.views WHERE is_ms_shipped=0")
        columns = [row[0] for row in rows(db, "SELECT name FROM sys.columns WHERE object_id=OBJECT_ID(N'dbo.JEV_OrgIdentity',N'U') ORDER BY column_id")]
        _check_org_projection(names, views, columns)
        names.discard('JEV_OrgIdentity')  # not part of the portable 11/14 table contract
        dependencies = rows(db, "SELECT name FROM sys.triggers WHERE is_ms_shipped=0")
        dependencies += rows(db, "SELECT name FROM sys.objects WHERE is_ms_shipped=0 AND type IN ('P','PC','FN','IF','TF','AF','SN','SP','SO')")
        dependencies += rows(db, "SELECT name FROM sys.foreign_keys WHERE OBJECT_NAME(parent_object_id) IN (%s,%s,%s) OR OBJECT_NAME(referenced_object_id) IN (%s,%s,%s)", (*physical_tables, *physical_tables))
        dependencies += rows(db, "SELECT name FROM sys.check_constraints WHERE OBJECT_NAME(parent_object_id) IN (%s,%s,%s)", physical_tables)
        dependencies += rows(db, "SELECT name FROM sys.tables WHERE name IN (%s,%s,%s) AND (is_replicated=1 OR is_merge_published=1 OR is_tracked_by_cdc=1)", physical_tables)
    else:
        found = rows(db, "SELECT TABLE_NAME,ENGINE,TABLE_TYPE,CREATE_OPTIONS FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA=DATABASE()")
        if any(kind != 'BASE TABLE' or str(engine_name).lower() != 'innodb' or options for _, engine_name, kind, options in found):
            raise DataError('MySQL核心库包含视图或非InnoDB表，须先人工核对。')
        names = {name for name, _, _, _ in found}
        dependencies = rows(db, 'SELECT ROUTINE_NAME FROM INFORMATION_SCHEMA.ROUTINES WHERE ROUTINE_SCHEMA=DATABASE()')
        dependencies += rows(db, 'SELECT EVENT_NAME FROM INFORMATION_SCHEMA.EVENTS WHERE EVENT_SCHEMA=DATABASE()')
        dependencies += rows(db, 'SELECT TRIGGER_NAME FROM INFORMATION_SCHEMA.TRIGGERS WHERE TRIGGER_SCHEMA=DATABASE()')
        dependencies += rows(db, 'SELECT CONSTRAINT_NAME FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE WHERE CONSTRAINT_SCHEMA=DATABASE() AND '
                             '(TABLE_NAME IN (%s,%s,%s) OR REFERENCED_TABLE_NAME IN (%s,%s,%s)) AND REFERENCED_TABLE_NAME IS NOT NULL', (*TABLES, *TABLES))
        dependencies += rows(db, "SELECT CONSTRAINT_NAME FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS WHERE CONSTRAINT_SCHEMA=DATABASE() AND TABLE_NAME IN (%s,%s,%s) AND CONSTRAINT_TYPE='CHECK'", TABLES)
    if dependencies: raise DataError('外部核心库存在视图、触发器或旧表依赖，禁止自动退役。')
    if names - CURRENT - set(TABLES) - set(stages): raise DataError('外部核心库包含未知业务表，禁止按名称清理。')
    if not CURRENT <= names: raise DataError('外部核心存储合同不完整。')
    return names


def _default(value):
    if value is None: return None
    value = str(value).strip()
    while value.startswith('(') and value.endswith(')'): value = value[1:-1].strip()
    if value.startswith("N'"): value = value[1:]
    if value.startswith("'") and value.endswith("'"): value = value[1:-1].replace("''", "'")
    return value


def shape(db, engine, logical, actual=None, *, allow_missing_indexes=False):
    actual = actual or logical; contract = PORTABLE_TABLES[logical]
    dialect = StorageDialect(engine)
    if engine == 'mssql':
        special = rows(db, "IF OBJECT_ID('sys.masked_columns') IS NOT NULL EXEC sp_executesql N'SELECT name FROM sys.masked_columns WHERE object_id=OBJECT_ID(@t) AND is_masked=1',N'@t nvarchar(128)',%s", ('dbo.' + physical(actual),))
        special += rows(db, "IF COL_LENGTH('sys.columns','encryption_type') IS NOT NULL EXEC sp_executesql N'SELECT name FROM sys.columns WHERE object_id=OBJECT_ID(@t) AND encryption_type IS NOT NULL',N'@t nvarchar(128)',%s", ('dbo.' + physical(actual),))
        if special: raise DataError('旧表包含掩码或列加密行为，禁止将处理后的值当作原始数据归档。')
        columns = rows(db, 'SELECT c.name,t.name,c.max_length,c.is_nullable,c.is_identity,c.is_computed,c.is_sparse,c.is_rowguidcol,d.definition '
                       'FROM sys.columns c JOIN sys.types t ON c.user_type_id=t.user_type_id '
                       'LEFT JOIN sys.default_constraints d ON c.default_object_id=d.object_id '
                       'WHERE c.object_id=OBJECT_ID(%s) ORDER BY c.column_id', ('dbo.' + physical(actual),))
        actual_columns = []
        for name, typ, size, nullable, generated, computed, sparse, guid, default in columns:
            if computed or sparse or guid: raise DataError('旧表包含额外列行为，禁止维护。')
            rendered = typ.upper()
            if rendered in {'NVARCHAR','VARCHAR','CHAR'}:
                length = 'MAX' if size == -1 else str(size // 2 if rendered == 'NVARCHAR' else size)
                rendered += '(' + length + ')'
            actual_columns.append((name, rendered, bool(nullable), bool(generated), _default(default)))
        indexes = rows(db, 'SELECT i.name,i.is_primary_key,i.is_unique,i.has_filter,i.is_disabled,ic.is_included_column,ic.key_ordinal,c.name,ic.is_descending_key '
                       'FROM sys.indexes i JOIN sys.index_columns ic ON i.object_id=ic.object_id AND i.index_id=ic.index_id '
                       'JOIN sys.columns c ON ic.object_id=c.object_id AND ic.column_id=c.column_id '
                       'WHERE i.object_id=OBJECT_ID(%s) AND i.index_id>0 ORDER BY i.name,ic.key_ordinal', ('dbo.' + physical(actual),))
        gathered = {}
        for name, primary, unique, filtered, disabled, included, ordinal, column, descending in indexes:
            if filtered or disabled or included or descending or ordinal < 1:
                raise DataError('旧表索引行为不符合历史合同。')
            index = gathered.setdefault('PRIMARY' if primary else name, {'unique': bool(unique), 'columns': []})
            index['columns'].append(column)
    else:
        columns = rows(db, 'SELECT COLUMN_NAME,COLUMN_TYPE,IS_NULLABLE,EXTRA,COLUMN_DEFAULT,GENERATION_EXPRESSION,COLLATION_NAME '
                       'FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION', (actual,))
        actual_columns = []
        for name, typ, nullable, extra, default, generated, collation in columns:
            if generated or extra not in {'','auto_increment'} or collation not in {None, 'utf8mb4_bin'}:
                raise DataError('旧表列行为或排序规则不符合历史合同。')
            actual_columns.append((name, re.sub(r'^BIGINT\(\d+\)$', 'BIGINT', typ.upper()), nullable == 'YES', extra == 'auto_increment', _default(default)))
        indexes = rows(db, 'SELECT INDEX_NAME,NON_UNIQUE,SEQ_IN_INDEX,COLUMN_NAME,SUB_PART,COLLATION,INDEX_TYPE,IS_VISIBLE '
                       'FROM INFORMATION_SCHEMA.STATISTICS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s ORDER BY INDEX_NAME,SEQ_IN_INDEX', (actual,))
        gathered = {}
        for name, non_unique, ordinal, column, subpart, direction, typ, visible in indexes:
            if subpart is not None or direction != 'A' or typ != 'BTREE' or visible != 'YES' or not column:
                raise DataError('旧表索引行为不符合历史合同。')
            gathered.setdefault(name, {'unique': not non_unique, 'columns': []})['columns'].append(column)
    expected = [(c.name, dialect.column_type(c), c.nullable, c.generated == 'identity',
                 _default(dialect.literal(c.default)) if c.has_default and c.kind not in {'json','text'} else None)
                for c in contract.columns]
    expected_indexes = {'PRIMARY': {'unique': True, 'columns': list(contract.primary_key)}}
    expected_indexes.update({i.name: {'unique': i.unique, 'columns': list(i.columns)} for i in contract.indexes})
    missing = set(expected_indexes) - set(gathered)
    allowed_missing = {i.name for i in contract.indexes if not i.unique} if allow_missing_indexes else set()
    if (actual_columns != expected or not missing <= allowed_missing
            or any(value != expected_indexes.get(name) for name, value in gathered.items())):
        raise DataError('外部旧表字段、类型、默认值或索引发生漂移，禁止维护。')
    result = {'columns': actual_columns, 'indexes': gathered}
    if allow_missing_indexes: result['missing_indexes'] = sorted(missing)
    return result


def content(db, engine, logical, actual=None):
    actual = actual or logical; contract = PORTABLE_TABLES[logical]
    columns = ','.join(q(c.name, engine) for c in contract.columns)
    order = ','.join(q(c, engine) for c in contract.primary_key)
    values = [tuple(_normalized(v) for v in row) for row in rows(db, f'SELECT {columns} FROM {q(actual, engine)} ORDER BY {order}')]
    high = None
    if logical == 'attendance_records':
        if engine == 'mssql':
            found = rows(db, 'SELECT CONVERT(bigint,last_value) FROM sys.identity_columns WHERE object_id=OBJECT_ID(%s)', ('dbo.' + physical(actual),))
            high = int(found[0][0]) if found and found[0][0] is not None else None
        else:
            execute(db, 'SET SESSION information_schema_stats_expiry=0')
            found = rows(db, 'SELECT AUTO_INCREMENT FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s', (actual,))
            high = max(0, int(found[0][0] or 1) - 1)
    return {'count': len(values), 'digest': _row_digest(values), 'highwater': high, 'values': values}


@contextmanager
def transaction(db, engine):
    execute(db, 'BEGIN TRANSACTION' if engine == 'mssql' else 'START TRANSACTION')
    try:
        yield
        execute(db, 'COMMIT TRANSACTION' if engine == 'mssql' else 'COMMIT')
    except BaseException:
        execute(db, 'IF @@TRANCOUNT>0 ROLLBACK TRANSACTION' if engine == 'mssql' else 'ROLLBACK')
        raise


@contextmanager
def locked(db, engine, names):
    """Lock exact allowlisted tables; MySQL retains remaining table locks across DROP."""
    names = sorted(set(names) | {'kingdee_settings'})
    if engine == 'mssql':
        with transaction(db, engine):
            execute(db, 'SET LOCK_TIMEOUT 2000')
            for name in names: rows(db, f'SELECT COUNT_BIG(*) FROM {q(name, engine)} WITH (TABLOCKX,HOLDLOCK)')
            yield
    else:
        execute(db, 'SET autocommit=0')
        execute(db, 'SET SESSION lock_wait_timeout=2')
        try:
            execute(db, 'LOCK TABLES ' + ','.join(q(name, engine) + ' WRITE' for name in names))
            try:
                yield
                execute(db, 'COMMIT')
            except BaseException:
                execute(db, 'ROLLBACK'); raise
        finally:
            execute(db, 'UNLOCK TABLES'); execute(db, 'SET autocommit=1')
