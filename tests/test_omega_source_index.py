"""Committed Python index: inspect only explicit Git snapshots, never execute source."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import pytest

SCRIPT=Path(__file__).resolve().parents[1]/"scripts/omega_source_index.py"

def git(repo,*args):
    return subprocess.check_output(["git","-C",str(repo),*args],text=True).strip()

@pytest.fixture
def snapshots(tmp_path):
    repo=tmp_path/"repo"
    repo.mkdir()
    git(repo,"init","-q")
    git(repo,"config","user.name","Fixture")
    git(repo,"config","user.email","fixture@example.invalid")
    (repo/"code.py").write_text("import math\nclass Thing:\n    def run(self):\n        return math.sqrt(4)\n# PRIVATE_SENTINEL\n")
    (repo/"removed.py").write_text("x=1\n")
    (repo/"same.py").write_text("def stable():\n    return 1\n")
    (repo/"secret.env").write_text("PRIVATE_SENTINEL\n")
    (repo/"linked.py").symlink_to("/etc/passwd")
    git(repo,"add",".")
    git(repo,"commit","-qm","first")
    old=git(repo,"rev-parse","HEAD")
    (repo/"code.py").write_text("import math\ndef revised():\n    return math.sqrt(9)\n")
    (repo/"removed.py").unlink()
    (repo/"added.py").write_text("def added():\n    return 2\n")
    git(repo,"add","-A")
    git(repo,"commit","-qm","second")
    new=git(repo,"rev-parse","HEAD")
    (repo/"code.py").write_text("raise RuntimeError('UNCOMMITTED_SENTINEL')\n")
    (repo/"untracked.py").write_text("UNTRACKED_SENTINEL")
    return repo,old,new

def run(repo,commit,*args):
    return subprocess.run([sys.executable,str(SCRIPT),"--repo",str(repo),"--commit",commit,*args],capture_output=True,text=True,timeout=20)

def opaque(value):
    return hashlib.sha256(value.encode()).hexdigest()

def test_index_committed_code_and_relationships(snapshots):
    repo,old,new=snapshots
    p=run(repo,old)
    assert p.returncode==0,p.stderr
    report=json.loads(p.stdout)
    assert report["commit"]==old
    rows={r["path_id"]:r for r in report["files"]}
    assert set(rows)=={opaque("code.py"),opaque("removed.py"),opaque("same.py")}
    row=rows[opaque("code.py")]
    assert row["sha256"]==hashlib.sha256(subprocess.check_output(["git","-C",str(repo),"show",old+":code.py"])).hexdigest()
    assert row["counts"]=={"classes":1,"functions":1,"imports":1,"calls":1}
    assert {x["kind"] for x in row["relationships"]}=={"class","function","import","call"}
    assert row["call_resolution"]=="unresolved_static_syntax"
    for forbidden in ("PRIVATE_SENTINEL","UNCOMMITTED_SENTINEL","UNTRACKED_SENTINEL","code.py","math.sqrt","Thing","/etc/passwd"):
        assert forbidden not in p.stdout+p.stderr

def test_delta_only_parses_changed_blobs(snapshots):
    repo,old,new=snapshots
    p=run(repo,new,"--previous",old)
    assert p.returncode==0,p.stderr
    report=json.loads(p.stdout)
    assert report["changes"]=={"added":1,"modified":1,"removed":1,"unchanged":1}
    assert {r["path_id"] for r in report["files"]}=={opaque("code.py"),opaque("added.py")}
    assert report["removed"]==[opaque("removed.py")]
    assert "UNCOMMITTED_SENTINEL" not in p.stdout+p.stderr

def test_reject_non_exact_commit(snapshots):
    repo,_,_=snapshots
    p=run(repo,"HEAD")
    assert p.returncode!=0 and "INVALID_COMMIT" in p.stderr
    assert not p.stdout

def test_syntax_error_is_not_reported_as_indexed(snapshots):
    repo,_,_=snapshots
    (repo/"bad.py").write_text("def malformed(SECRET_SENTINEL\n")
    git(repo,"add","bad.py")
    git(repo,"commit","-qm","invalid")
    p=run(repo,git(repo,"rev-parse","HEAD"))
    assert p.returncode!=0 and "INVALID_PYTHON" in p.stderr
    assert "SECRET_SENTINEL" not in p.stderr and not p.stdout


def test_classifies_languages_without_opening_source_blobs(snapshots):
    repo,old,_=snapshots
    paths = {"sample.PYI":"PYTHON","x.MJS":"JAVASCRIPT","view.TSX":"TYPESCRIPT",
             "tool.CXX":"CPP","script.BASH":"SHELL",".env.example":"CONFIG","a.yaml":"CONFIG",
             "data.json":"STRUCTURED_JSON","package.json":"CONFIG","shared.h":"AMBIGUOUS_HEADER",
             "run-no-extension":"UNKNOWN","profile.jsonl":"STRUCTURED_JSON","one\tline.sql":"SQL"}
    for path in paths:
        (repo/path).write_bytes(b"\x00\xff not valid source or a readable config; PRIVATE_SENTINEL")
    git(repo,"add","-A"); git(repo,"commit","-qm","classify")
    r=run(repo,git(repo,"rev-parse","HEAD"),"--previous",old,"--classify")
    assert r.returncode==0,r.stderr
    d=json.loads(r.stdout)
    assert d["schema"]=="omega.committed-file-classification.v1"
    assert d["file_contents_read"] is False
    assert d["production_accepted"] is False
    out={row["path_id"]:row for row in d["files"]}
    assert {p:out[opaque(p)]["category"] for p in paths}==paths
    assert opaque("linked.py") not in out
    assert opaque("removed.py") in {x["path_id"] for x in d["removed"]}
    assert out[opaque("code.py")]["change"]=="MODIFIED"
    assert sum(d["counts"].values())==len(out)
    assert "PRIVATE_SENTINEL" not in r.stdout+r.stderr and ".env.example" not in r.stdout
    assert not d["source_executed"]


def test_classification_also_denies_symbolic_ref(snapshots):
    repo,_,_=snapshots
    r=run(repo,"HEAD","--classify")
    assert r.returncode==2 and not r.stdout and "INVALID_COMMIT" in r.stderr


def test_classification_does_not_call_blob_reader(snapshots, monkeypatch):
    from scripts import omega_source_index as m
    repo,old,_=snapshots
    def reject(*unused): raise AssertionError("file contents are out of scope")
    monkeypatch.setattr(m.GitSnapshot,"blob",reject)
    d=m.classify_snapshot(repo,old)
    assert d["counts"]=={"PYTHON":3,"CONFIG":1}
