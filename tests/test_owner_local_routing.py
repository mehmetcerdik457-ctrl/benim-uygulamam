"""Signed local-first contract; loopback test transport stands in for model daemon."""
import json
import pytest
from test_backend_owner_v1 import gate, signed_headers, post
import server

@pytest.fixture
def local_model(monkeypatch):
    monkeypatch.setenv("OMEGA_LOCAL_ENABLED","true")
    monkeypatch.setenv("OMEGA_LOCAL_MODEL","llama3.2:3b")
    calls=[]
    def transport(req):
        calls.append(req)
        assert req.full_url == "http://127.0.0.1:11434/api/chat"
        assert not req.has_header("Authorization")
        data=json.loads(req.data)
        assert data["model"]=="llama3.2:3b"
        assert data["stream"] is False
        assert data["options"]["num_predict"]==1024
        return {"message":{"content":"Yerel test yaniti"},"done":True}
    monkeypatch.setattr(server,"_external_json",transport)
    return calls

def signed(gate,payload):
    url,owner,device=gate
    raw=json.dumps(payload).encode()
    return post(url,raw,signed_headers(owner,device,raw))

@pytest.mark.parametrize("provider",["local","auto"])
def test_local_route_without_external_consent(gate,local_model,provider):
    status,data=signed(gate,{"provider":provider,"message":"Merhaba"})
    assert status==200
    assert data["provider"]=="local" and data["text"]=="Yerel test yaniti"
    assert len(local_model)==1

def test_local_disabled_fail_closed(gate,local_model,monkeypatch):
    monkeypatch.setenv("OMEGA_LOCAL_ENABLED","false")
    status,data=signed(gate,{"provider":"local","message":"Merhaba"})
    assert status==503 and not local_model

def test_local_failure_does_not_send_to_cloud(gate,local_model,monkeypatch):
    calls=[]
    def fail(req):
        calls.append(req.full_url)
        raise RuntimeError("private upstream detail")
    monkeypatch.setattr(server,"_external_json",fail)
    monkeypatch.setenv("OMEGA_EXTERNAL_PROVIDERS","gemini")
    monkeypatch.setenv("GEMINI_API_KEY","fixture-only")
    monkeypatch.setenv("GEMINI_MODEL","fixture-model")
    monkeypatch.setenv("OMEGA_AUTO_ORDER","gemini")
    status,data=signed(gate,{"provider":"auto","message":"Merhaba","allow_external":True})
    assert status==502 and calls==["http://127.0.0.1:11434/api/chat"]
    assert "private upstream detail" not in str(data)

def test_local_rejects_attachment_and_invalid_model(gate,local_model,monkeypatch):
    assert signed(gate,{"provider":"local","message":"Merhaba","attachments":[{"name":"private"}]})[0]==400
    monkeypatch.setenv("OMEGA_LOCAL_MODEL","https://example.invalid/model")
    assert signed(gate,{"provider":"local","message":"Merhaba"})[0]==503
    assert not local_model

def test_unsigned_local_request_is_denied(gate,local_model):
    url,_,_=gate
    assert post(url,b'{"provider":"local","message":"Merhaba"}',{"Content-Type":"application/json"})[0]==403
    assert not local_model
