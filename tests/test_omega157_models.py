import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import pytest
import omega157_models as models


@pytest.mark.parametrize("remote,body,expected", [
    (True, {"data": [{"id": "test-model"}]}, "test-model"),
    (False, {"models": [{"name": "test:1b"}]}, "test:1b"),
])
def test_select(monkeypatch, remote, body, expected):
    def transport(req):
        assert bool(req.get_header("Authorization")) == remote
        return body
    monkeypatch.setattr(models.server, "_external_json", transport)
    monkeypatch.setattr("builtins.input", lambda _: "1")
    assert models.choose(remote, "synthetic") == expected


def test_empty(monkeypatch):
    monkeypatch.setattr(models.server, "_external_json", lambda _: {"data": []})
    with pytest.raises(SystemExit):
        models.choose(True, "synthetic")
