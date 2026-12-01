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


@pytest.fixture
def deepseek_outbound(monkeypatch, outbound):
    monkeypatch.setenv("OMEGA_EXTERNAL_PROVIDERS", "deepseek,gemini,anthropic")
    monkeypatch.setenv("OMEGA_AUTO_ORDER", "deepseek,gemini")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "SYNTHETIC_DEEPSEEK_FIXTURE")
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-fixture")
    def send(req):
        outbound.append(req)
        return {"choices": [{"message": {"content": "DeepSeek fixture reply", "reasoning_content": "private reasoning fixture"}}]}
    monkeypatch.setattr(server, "_external_json", send)
    return outbound

@pytest.mark.parametrize("provider", ["deepseek", "auto"])
def test_deepseek_signed_route(gate, deepseek_outbound, provider):
    status, data = signed(gate, {"message":"Merhaba", "provider":provider, "allow_external":True})
    assert status == 200
    assert data["provider"] == "deepseek"
    assert data["model"] == "deepseek-fixture"
    assert data["text"] == "DeepSeek fixture reply"
    assert "private reasoning fixture" not in str(data)
    assert len(deepseek_outbound) == 1
    req = deepseek_outbound[0]
    assert req.full_url == "https://api.deepseek.com/chat/completions"
    assert req.get_header("Authorization") == "Bearer SYNTHETIC_DEEPSEEK_FIXTURE"
    body = json.loads(req.data)
    assert body["model"] == "deepseek-fixture"
    assert body["messages"] == [{"role":"user", "content":"Merhaba"}]
    assert 0 < body["max_tokens"] <= 1024
    assert body.get("stream", False) is False

@pytest.mark.parametrize("case,expected", [("no_consent",403), ("missing_key",503),
    ("disabled",503), ("bad_model",503), ("attachments",400)])
def test_deepseek_no_unapproved_traffic(gate, deepseek_outbound, monkeypatch, case, expected):
    payload = {"message":"Merhaba", "provider":"deepseek", "allow_external":True}
    if case == "no_consent": payload.pop("allow_external")
    if case == "missing_key": monkeypatch.delenv("DEEPSEEK_API_KEY")
    if case == "disabled": monkeypatch.setenv("OMEGA_EXTERNAL_PROVIDERS", "gemini")
    if case == "bad_model": monkeypatch.setenv("DEEPSEEK_MODEL", "https://untrusted.invalid/model")
    if case == "attachments": payload["attachments"] = [{"name":"private"}]
    status, _ = signed(gate,payload)
    assert status == expected
    assert not deepseek_outbound

def test_deepseek_invalid_or_reasoning_only_reply(gate, deepseek_outbound, monkeypatch):
    def send(req):
        deepseek_outbound.append(req)
        return {"choices":[{"message":{"content":None,"reasoning_content":"not a public reply"}}]}
    monkeypatch.setattr(server,"_external_json",send)
    status, data = signed(gate,{"message":"Merhaba","provider":"deepseek","allow_external":True})
    assert status == 502
    assert "not a public reply" not in str(data)
    assert len(deepseek_outbound) == 1

def test_deepseek_failure_has_no_paid_fallback(gate, deepseek_outbound, monkeypatch):
    def fail(req):
        deepseek_outbound.append(req)
        raise RuntimeError("sensitive fixture detail")
    monkeypatch.setattr(server,"_external_json",fail)
    status, data = signed(gate,{"message":"Merhaba","provider":"auto","allow_external":True})
    assert status == 502
    assert "sensitive fixture detail" not in str(data)
    assert len(deepseek_outbound) == 1
    assert deepseek_outbound[0].full_url == "https://api.deepseek.com/chat/completions"
