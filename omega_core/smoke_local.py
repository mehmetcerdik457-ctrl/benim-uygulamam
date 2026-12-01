"""Smoke test for a disposable Compose stack. Fixture key only."""
import base64
import hashlib
import json
import subprocess
import sys
import time
import http.client
import socket
import os
import uuid

SOCKET = os.path.join(os.environ['OMEGA_API_SOCKET_DIR'], 'omega.sock')
device = 'ci-compose-fixture'


class UnixHTTP(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(10)
        self.sock.connect(SOCKET)


def request(path, data=None, headers=None):
    conn = UnixHTTP('localhost')
    try:
        conn.request('GET' if data is None else 'POST', path, body=data, headers=headers or {})
        r = conn.getresponse()
        return r.status, json.loads(r.read())
    finally:
        conn.close()


def main():
    status, result = request('/api/health')
    assert status == 200 and result['database'] == 'reachable' and result['production_accepted'] is False
    path = '/api/v1/entities'
    body = json.dumps({'entity_key': 'compose-' + uuid.uuid4().hex, 'payload': {'fixture': True}}).encode()
    assert request(path, body)[0] == 401
    stamp, nonce = str(int(time.time())), uuid.uuid4().hex
    canonical = json.dumps(['OMEGA-REQUEST-V1', device, 'POST', path, stamp, nonce, hashlib.sha256(body).hexdigest()], separators=(',', ':')).encode('ascii')
    sig = subprocess.run(['openssl','dgst','-sha256','-sign',sys.argv[1]], input=canonical, capture_output=True, check=True).stdout
    headers = {'x-device-id':device, 'x-omega-timestamp':stamp, 'x-omega-nonce':nonce, 'x-omega-signature':base64.b64encode(sig).decode()}
    assert request(path, b'{}', headers)[0] == 401
    status, result = request(path, body, headers)
    assert status == 201 and result['version'] == 1
    uuid.UUID(result['id'])
    assert request(path, body, headers)[0] == 409
    print('COMPOSE_SIGNED_HTTP_SMOKE=PASS')


if __name__ == '__main__':
    main()
