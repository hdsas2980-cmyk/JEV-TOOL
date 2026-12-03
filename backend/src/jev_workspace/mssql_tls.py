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
    options['encryption'] = 'require'
    options['tds_version'] = '7.4'  # Certificate checking must not require SQL Server 2022/TDS8.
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
        text = '[jev_verified]\nhost = '+host+'\nport = '+str(port)+'\ntds version = 7.4\nencryption = require\n'
        if mode == 'verify':
            text += 'ca file = '+str(ca).replace('\\','/')+'\ncheck certificate hostname = yes\ncertificate hostname = '+(server_name or host)+'\n'
        config.write_text(text, encoding='utf-8')
        before = {key:os.environ.get(key) for key in ENV_KEYS}
        try:
            for key in ENV_KEYS:
                os.environ.pop(key, None)
            os.environ['FREETDSCONF'] = str(config)
            options['server'] = 'jev_verified'
            yield options
        finally:
            for key,value in before.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
