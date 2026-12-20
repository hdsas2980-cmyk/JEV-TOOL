"""Verified FreeTDS configuration for explicitly opted-in MSSQL connections.

FreeTDS ``encryption=require`` alone does not validate the peer. Keep a private,
credential-free config alive during connect; the shared factory serializes every
MSSQL connection so temporary native environment options cannot cross callers.
"""
from contextlib import contextmanager
from ipaddress import ip_address
import os
from pathlib import Path
import re
import ssl
import tempfile
from threading import RLock

CONNECT_LOCK = RLock()
ENV_KEYS = ('FREETDSCONF', 'FREETDS', 'TDSHOST', 'TDSPORT', 'TDSVER', 'TDSQUERY', 'DSQUERY', 'TDSDUMP', 'TDSDUMPCONFIG')
MODES = ('verify', 'local-encrypted')


# Shared protocol profiles. Business sources keep their configured TDS version;
# core storage may opt in only on the numeric IPv4 loopback endpoint.
CORE_KEY = 'JEV_STORAGE_MSSQL_PROFILE'
STRICT = 'encrypted'
LOCAL_2012 = 'local-2012'
SOURCE_TDS = '7.0'
TDS_VERSIONS = ('7.0', '7.1', '7.2', '7.3', '7.4')


def source_options(version=None):
    version = version or SOURCE_TDS
    if version not in TDS_VERSIONS:
        raise ValueError('TDS 版本不受支持。')
    return {'tds_version': version, 'encryption': 'request'}


def encrypted_options():
    return {'tds_version': '7.4', 'encryption': 'require'}


def core_options(saved):
    profile = saved.get(CORE_KEY, STRICT)
    if profile == STRICT:
        return encrypted_options()
    if profile != LOCAL_2012:
        raise ValueError('SQL Server 核心库连接策略无效。')
    if saved.get('JEV_STORAGE_HOST') != '127.0.0.1' or 'JEV_STORAGE_TLS_MODE' in saved:
        raise ValueError('SQL Server 2012 本机兼容仅允许核心库主机 127.0.0.1，不支持远程或采集连接。')
    return dict(source_options(), local_compat=True)


def profile_note(saved):
    if saved.get(CORE_KEY) == LOCAL_2012:
        return '本机兼容 TDS 7.0（不保证加密）。'
    return '强制加密 TDS 7.4。'


@contextmanager
def isolated_environment():
    """Only under CONNECT_LOCK: prevent native host/port/protocol overrides."""
    before = {key: os.environ.get(key) for key in ENV_KEYS}
    try:
        for key in ENV_KEYS:
            os.environ.pop(key, None)
        yield
    finally:
        for key, value in before.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def validate_policy(host, mode, ca_file='', server_name=''):
    if mode not in MODES:
        raise ValueError('SQL Server TLS策略无效。')
    if server_name:
        try:
            ip_address(server_name)
        except ValueError:
            if not re.fullmatch(r'[A-Za-z0-9_.-]{1,253}', server_name):
                raise ValueError('证书服务器名无效，不接受URL、端口参数或换行。')
    if mode == 'local-encrypted':
        try:
            local = ip_address(host).is_loopback
        except ValueError:
            local = False
        if not local or ca_file or server_name:
            raise ValueError('仅本机加密例外只允许明确回环IP，且不得同时填写CA或证书服务器名。')


@contextmanager
def connection_options(kwargs, *, ca_file, mode='verify', server_name=''):
    """Caller MUST hold CONNECT_LOCK, including for legacy non-opted-in connects."""
    options = dict(kwargs)
    host = str(options.get('server', ''))
    validate_policy(host, mode, ca_file, server_name)
    if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,253}', host):
        raise ValueError('SQL Server主机无效。')
    options.update(encrypted_options())
    port = int(options.get('port', 1433))
    if not 1 <= port <= 65535:
        raise ValueError('SQL Server端口无效。')
    options['port'] = port
    if mode == 'verify':
        if not ca_file:
            raise ValueError('SQL Server采集连接须配置TLS CA文件；本机测试可明确选择仅本机加密例外。')
        ca = Path(ca_file).expanduser().resolve(strict=True)
        if not ca.is_file() or any(c in str(ca) for c in '\r\n\x00'):
            raise ValueError('SQL Server TLS CA文件无效。')
        ssl.create_default_context(cafile=str(ca))
    with tempfile.TemporaryDirectory(prefix='jev-mssql-tls-') as folder:
        config = Path(folder)/'freetds.conf'
        text = (f"[jev_verified]\nhost = {host}\nport = {port}\n"
                f"tds version = {options['tds_version']}\nencryption = {options['encryption']}\n")
        if mode == 'verify':
            text += 'ca file = '+str(ca).replace('\\','/')+'\ncheck certificate hostname = yes\ncertificate hostname = '+(server_name or host)+'\n'
        config.write_text(text, encoding='utf-8')
        with isolated_environment():
            os.environ['FREETDSCONF'] = str(config)
            options['server'] = 'jev_verified'
            yield options
