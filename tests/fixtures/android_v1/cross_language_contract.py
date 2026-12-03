"""Real JDK-produced dual signatures over the exact PR37 Android canonical bytes."""
import base64
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import pytest

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'backend'))
import owner_auth_v1 as auth

@pytest.fixture
def fixture(tmp_path,monkeypatch):
    src=ROOT/'tests/fixtures/android_v1'
    raw_source=(src/'OmegaV1Envelope.java').read_bytes()
    assert hashlib.sha1(b'blob '+str(len(raw_source)).encode()+b'\0'+raw_source).hexdigest()=='68f48a0485eb9de44d66796055214e7f857c4d8d'
    subprocess.run(['javac','-d',str(tmp_path),str(src/'OmegaV1Envelope.java'),str(src/'JavaEnvelopeFixture.java')],check=True,timeout=30)
    owner,device,identity,op,dp,canonical=subprocess.check_output(['java','-cp',str(tmp_path),'com.mehmetcerdik.ownerai.JavaEnvelopeFixture'],text=True,timeout=15).splitlines()
    for name,value in {'OMEGA_OWNER_ID':'fixture-owner','OMEGA_DEVICE_ID':identity,'OMEGA_OWNER_PUBLIC_DER_B64':owner,
                       'OMEGA_DEVICE_PUBLIC_DER_B64':device,'OMEGA_NONCE_DB':str(tmp_path/'nonce.sqlite')}.items():
        monkeypatch.setenv(name,value)
    h={'X-Omega-Owner-Id':'fixture-owner','X-Omega-Device-Id':identity,'X-Omega-Timestamp':'1700000000',
       'X-Omega-Nonce':'0123456789abcdef0123456789abcdef','X-Omega-Owner-Proof':op,'X-Omega-Device-Proof':dp}
    body=b'{"message":"Merhaba"}'
    actual=auth.canonical('POST',auth.PATH,body,h['X-Omega-Timestamp'],h['X-Omega-Nonce'],h['X-Omega-Owner-Id'],identity)
    assert base64.urlsafe_b64encode(actual).decode().rstrip('=')==canonical
    return h,body,owner,device

def test_java_dual_proof_and_durable_replay(fixture):
    h,b,*_=fixture
    assert auth.authorize(h,b,now=1700000000)==(True,'OWNER_AUTH_VERIFIED')
    assert auth.authorize(h,b,now=1700000000)==(False,'OWNER_AUTH_REPLAY_OR_STORAGE_DENIED')

@pytest.mark.parametrize('change',['body','owner_proof','device_proof','expired','route','method','encoding','same_key','fingerprint'])
def test_fail_closed(fixture,monkeypatch,change):
    h,b,owner,device=fixture
    kwargs={'now':1700000000}
    if change=='body': b=b'{}'
    if change=='owner_proof': h['X-Omega-Owner-Proof']=h['X-Omega-Device-Proof']
    if change=='device_proof': h['X-Omega-Device-Proof']=h['X-Omega-Owner-Proof']
    if change=='expired': kwargs['now']=1700000031
    if change=='route': kwargs['path']='/api/v1/entities'
    if change=='method': kwargs['method']='GET'
    if change=='encoding': h['X-Omega-Owner-Proof']+='='
    if change=='same_key':
        monkeypatch.setenv('OMEGA_OWNER_PUBLIC_DER_B64',device)
        h['X-Omega-Owner-Proof']=h['X-Omega-Device-Proof']
    if change=='fingerprint':
        monkeypatch.setenv('OMEGA_DEVICE_PUBLIC_DER_B64',owner)
    assert auth.authorize(h,b,**kwargs)[0] is False
