"""Observe a loopback SQL Server TLS certificate without login/SQL.

This is a validation helper, NOT product trust-on-first-use. Its public output is
untrusted until an operator explicitly approves it as an isolated test fixture.
Never install this output into production trust or package it with JEV.
"""
import argparse
import hashlib
from ipaddress import ip_address
import json
from pathlib import Path
import socket
import ssl
import struct


def exact(stream, count):
    result=b''
    while len(result)<count:
        more=stream.recv(count-len(result))
        if not more:
            raise EOFError('Server closed prelogin')
        result+=more
    return result


def message(stream):
    result=b''
    for _ in range(64):
        header=exact(stream,8)
        length=int.from_bytes(header[2:4],'big')
        if not 8<=length<=65535:
            raise ValueError('Invalid TDS frame')
        result+=exact(stream,length-8)
        if len(result)>1048576:
            raise ValueError('Prelogin response exceeds limit')
        if header[1]&1:
            return result
    raise ValueError('Too many prelogin frames')


def packet(payload):
    if len(payload)>65527:
        raise ValueError('Prelogin payload exceeds frame limit')
    return b'\x12\x01'+struct.pack('!H',len(payload)+8)+b'\x00\x00\x01\x00'+payload


def observe(host,port,output):
    if not ip_address(host).is_loopback or not 1<=port<=65535:
        raise ValueError('Only an explicit loopback test instance is allowed')
    output.mkdir(parents=True,exist_ok=False)
    prelogin=b'\x00\x00\x0b\x00\x06\x01\x00\x11\x00\x01\xff'+b'\0'*6+b'\x01'
    with socket.create_connection((host,port),timeout=4) as stream:
        stream.sendall(packet(prelogin));message(stream)
        # Observation only. The subsequent validation uses this as an explicitly
        # approved fixture and independently verifies CA and server-name failures.
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname=False;context.verify_mode=ssl.CERT_NONE
        incoming,outgoing=ssl.MemoryBIO(),ssl.MemoryBIO()
        tls=context.wrap_bio(incoming,outgoing,server_side=False,server_hostname=host)
        for _ in range(10):
            try:
                tls.do_handshake();break
            except ssl.SSLWantReadError:
                value=outgoing.read()
                if value:stream.sendall(packet(value))
                incoming.write(message(stream))
        else:
            raise ValueError('TLS prelogin did not complete')
        der=tls.getpeercert(binary_form=True)
    pem=output/'observed-untrusted-peer.pem'
    pem.write_text(ssl.DER_cert_to_PEM_cert(der),encoding='ascii')
    # CPython's decoder is only used in this validation script, not product code.
    info=ssl._ssl._test_decode_cert(str(pem.resolve()))
    report={'host':host,'port':port,'sha256':hashlib.sha256(der).hexdigest(),
            'subject':info['subject'],'notAfter':info['notAfter'],
            'scope':'untrusted public certificate observation; no SQL/login/server changes; not production trust'}
    (output/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--host',default='127.0.0.1')
    parser.add_argument('--port',type=int,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    print(json.dumps(observe(args.host,args.port,args.output)))
