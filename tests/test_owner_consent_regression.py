"""Explicit signed consent and SQLite resource regression (synthetic providers)."""
import json
import sqlite3
import pytest
from test_backend_owner_v1 import gate, signed_headers, post
import owner_auth_v1 as auth
import server

@pytest.mark.parametrize('fields', [{}, {'allow_external':False}, {'allow_external':'true'}, {'allow_external':None}, {'provider':'openai'}])
def test_openai_needs_signed_boolean_consent(gate, monkeypatch, fields):
    url, owner, device=gate
    calls=[]
    monkeypatch.setattr(server,'call_openai',lambda *a: calls.append(a) or ('mock','mock-model'))
    raw=json.dumps({'message':'Merhaba',**fields}).encode()
    status,data=post(url,raw,signed_headers(owner,device,raw))
    assert (status,data.get('error'),len(calls))==(403,'EXTERNAL_CONSENT_REQUIRED',0)

def test_nonce_connections_close_after_success_and_replay(gate, monkeypatch):
    url, owner, device=gate
    opened=[]
    real_connect=sqlite3.connect
    def tracked(*args, **kwargs):
        kwargs["check_same_thread"]=False; c=real_connect(*args,**kwargs); opened.append(c); return c
    monkeypatch.setattr(auth.sqlite3,'connect',tracked)
    raw=b'{"message":"Merhaba","provider":"openai","allow_external":true}'
    headers=signed_headers(owner,device,raw)
    assert post(url,raw,headers)[0]==200
    assert post(url,raw,headers)[0]==403
    assert len(opened)==2
    for c in opened:
        with pytest.raises(sqlite3.ProgrammingError, match='closed database'):
            c.execute('SELECT 1')
