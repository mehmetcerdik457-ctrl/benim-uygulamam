"""Owner-signed routing: no live paid traffic, mocked only HTTP transport."""
import json
import urllib.error
import pytest
from test_backend_owner_v1 import gate, signed_headers, post
import server

@pytest.fixture
def outbound(monkeypatch):
    calls=[]
    class Response:
        def __enter__(self): return self
        def __exit__(self,*args): return False
        def read(self,n=-1):
            if "wikipedia.org" in calls[-1].full_url:
                return b'{"query":{"search":[{"pageid":42,"title":"Public topic"}]}}'
            if "googleapis.com" in calls[-1].full_url:
                return b'{"candidates":[{"content":{"parts":[{"text":"fixture response"}]}}]}'
            return b'{"content":[{"type":"text","text":"fixture response"}]}'
    def send(req,timeout=None):
        calls.append(req)
        return Response()
    # Only external API transport is mocked; local signed HTTP uses a different opener.
    monkeypatch.setattr(server,"_external_json",lambda req: json.loads(send(req).read()),raising=False)
    monkeypatch.setenv("OMEGA_EXTERNAL_PROVIDERS","gemini,anthropic")
    monkeypatch.setenv("GEMINI_API_KEY","synthetic-gemini")
    monkeypatch.setenv("GEMINI_MODEL","gemini-fixture")
    monkeypatch.setenv("ANTHROPIC_API_KEY","synthetic-anthropic")
    monkeypatch.setenv("ANTHROPIC_MODEL","claude-fixture")
    monkeypatch.setenv("OMEGA_AUTO_ORDER","gemini,anthropic")
    monkeypatch.setenv("OMEGA_PUBLIC_RESEARCH_ENABLED","true")
    return calls

def signed(gate,payload):
    url,owner,device=gate
    raw=json.dumps(payload).encode()
    return post(url,raw,signed_headers(owner,device,raw))

@pytest.mark.parametrize("provider,expected", [("gemini","gemini"),("anthropic","anthropic"),("auto","gemini")])
def test_owner_explicit_external_provider(gate,outbound,provider,expected):
    status,data=signed(gate,{"message":"Merhaba","provider":provider,"allow_external":True})
    assert status==200
    assert data["provider"]==expected and data["text"]=="fixture response"
    assert len(outbound)==1

def test_no_implicit_external_consent(gate,outbound):
    assert signed(gate,{"message":"Merhaba","provider":"auto"})[0]==403
    assert not outbound

def test_missing_provider_does_not_fall_back(gate,outbound,monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    assert signed(gate,{"message":"Merhaba","provider":"gemini","allow_external":True})[0]==503
    assert not outbound

def test_public_research_returns_source_links(gate,outbound):
    status,data=signed(gate,{"message":"Public topic","provider":"research","allow_external":True,"public_query":True})
    assert status==200
    assert data["sources"]==[{"title":"Public topic","url":"https://en.wikipedia.org/?curid=42"}]
    assert data["source_scope"]=="public_search_results"
    assert len(outbound)==1

def test_research_rejects_attachments_and_missing_public_scope(gate,outbound):
    assert signed(gate,{"message":"Public topic","provider":"research","allow_external":True})[0]==403
    assert signed(gate,{"message":"Public topic","provider":"research","allow_external":True,"public_query":True,"attachments":[{"name":"private"}]})[0]==400
    assert not outbound

def test_no_fallback_after_provider_failure(gate,outbound,monkeypatch):
    def fail(req):
        outbound.append(req)
        raise RuntimeError("fixture private detail")
    monkeypatch.setattr(server,"_external_json",fail)
    status,data=signed(gate,{"message":"Merhaba","provider":"auto","allow_external":True})
    assert status==502 and "fixture private detail" not in str(data)
    assert len(outbound)==1
