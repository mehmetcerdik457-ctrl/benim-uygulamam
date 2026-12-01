import base64
import json
import os
import time
from uuid import uuid4
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from omega_core.security import Denied, message, verify


def signed():
    key = ec.generate_private_key(ec.SECP256R1())
    body = b'{"test":1}'
    h = {'x-device-id':'device1','x-omega-timestamp':'1000','x-omega-nonce':'a'*32}
    payload = message('device1','POST','/api/v1/entities','1000','a'*32,body)
    h['x-omega-signature'] = base64.b64encode(key.sign(payload, ec.ECDSA(hashes.SHA256()))).decode()
    return key.public_key(),body,h


def test_signed_request():
    key,body,h = signed()
    assert verify(key,'device1','POST','/api/v1/entities',body,h,now=1000) == ('device1','a'*32)


@pytest.mark.parametrize('change',['device','method','path','body','nonce','expired','signature','timestamp'])
def test_tampering_denied(change):
    key,body,h = signed()
    device,method,path,now = 'device1','POST','/api/v1/entities',1000
    if change == 'device': h['x-device-id'] = 'device2'
    if change == 'method': method = 'DELETE'
    if change == 'path': path = '/api/v1/other'
    if change == 'body': body = b'{}'
    if change == 'nonce': h['x-omega-nonce'] = 'b'*32
    if change == 'expired': now = 1061
    if change == 'signature': h['x-omega-signature'] = 'bad!'
    if change == 'timestamp': h['x-omega-timestamp'] = '1001'
    with pytest.raises(Denied):
        verify(key,device,method,path,body,h,now=now)


def test_real_database_signed_api():
    from fastapi.testclient import TestClient
    from psycopg import connect
    from omega_core.main import create_app
    dsn = os.environ['OMEGA_CI_API_DSN']
    expected = 'postgresql://omega_http:ci-ephemeral-only@127.0.0.1:5432/omega_schema4_disposable'
    assert dsn == expected
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    device = 'fixture-device'
    client = TestClient(create_app(dsn,device,pem))

    def headers(path, body):
        stamp,nonce = str(int(time.time())),uuid4().hex
        data = message(device,'POST',path,stamp,nonce,body)
        sig = base64.b64encode(key.sign(data,ec.ECDSA(hashes.SHA256()))).decode()
        return {'x-device-id':device,'x-omega-timestamp':stamp,'x-omega-nonce':nonce,'x-omega-signature':sig}

    path = '/api/v1/entities'
    body = json.dumps({'entity_key':uuid4().hex,'payload':{'active':True}}).encode()
    assert client.get('/api/health').status_code == 200
    assert client.post(path,content=body).status_code == 401
    h = headers(path,body)
    assert client.post(path,content=b'{}',headers=h).status_code == 401
    response = client.post(path,content=body,headers=h)
    assert response.status_code == 201, response.text
    uid = response.json()['id']
    assert client.post(path,content=body,headers=h).status_code == 409
    with connect(dsn) as conn:
        assert conn.execute('SELECT payload FROM schema4.core_entities WHERE id=%s',(uid,)).fetchone() == ({'active':True},)
        conn.execute('DELETE FROM schema4.core_entities WHERE id=%s',(uid,))
        tid = conn.execute('SELECT tombstone_id FROM schema4.tombstone_records WHERE record_id=%s',(uid,)).fetchone()[0]
    path = f'/api/v1/tombstone/restore/{tid}'
    r = client.post(path,content=b'',headers=headers(path,b''))
    assert r.status_code == 200, r.text
    assert r.json() == {'restored_id':uid,'new_version':2}
    assert client.post(path,content=b'',headers=headers(path,b'')).status_code == 409
    with connect(dsn) as conn:
        assert conn.execute('SELECT payload,version FROM schema4.core_entities WHERE id=%s',(uid,)).fetchone() == ({'active':True},2)
    missing = f'/api/v1/tombstone/restore/{uuid4()}'
    assert client.post(missing,content=b'',headers=headers(missing,b'')).status_code == 404
    assert client.post('/api/v1/entities',content=b'x'*65537).status_code == 413
