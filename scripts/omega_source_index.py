#!/usr/bin/env python3
"""Read-only bounded index of explicitly selected committed Python snapshots.

Hashes hide raw identifiers in reports, but are not anonymization. Run only in
an authorized, trusted local Git checkout. No source execution or worktree read.
"""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import sys
import time
import warnings

MAX_TREE_BYTES = 2 * 1024 * 1024
MAX_FILE_BYTES = 256 * 1024
MAX_TOTAL_BYTES = 4 * 1024 * 1024
MAX_FILES = 2000
MAX_NODES = 10000
MAX_RELATIONS = 40000
SHA = re.compile(r"[0-9a-f]{40}")

class IndexDenied(ValueError):
    pass

def digest(value):
    return hashlib.sha256(value if isinstance(value,bytes) else value.encode("utf-8")).hexdigest()

class GitSnapshot:
    def __init__(self, repo):
        self.repo = Path(repo).resolve(strict=True)
        if not (self.repo / ".git").is_dir() or (self.repo / ".git").is_symlink():
            raise IndexDenied("LOCAL_CHECKOUT_REQUIRED")
        self.deadline = time.monotonic() + 15
        self.env = {k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0",
                        GIT_OPTIONAL_LOCKS="0")
    def read(self, args, limit):
        cmd = ["git","--no-replace-objects","-c","protocol.allow=never","-C",str(self.repo),*args]
        buf = bytearray()
        with subprocess.Popen(cmd,env=self.env,stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as p:
            try:
                with selectors.DefaultSelector() as sel:
                    sel.register(p.stdout,selectors.EVENT_READ)
                    while True:
                        left=self.deadline-time.monotonic()
                        if left<=0 or not sel.select(left):
                            raise IndexDenied("INDEX_TIMEOUT")
                        chunk=os.read(p.stdout.fileno(),min(65536,limit+1-len(buf)))
                        if not chunk:
                            break
                        buf.extend(chunk)
                        if len(buf)>limit:
                            raise IndexDenied("INDEX_LIMIT")
                if p.wait(timeout=max(0.001,self.deadline-time.monotonic())):
                    raise IndexDenied("GIT_OBJECT_UNAVAILABLE")
            finally:
                if p.poll() is None:
                    p.kill()
                    p.wait()
        return bytes(buf)
    def tree(self, commit):
        if not SHA.fullmatch(commit):
            raise IndexDenied("INVALID_COMMIT")
        if self.read(["cat-file","-t",commit],32).strip()!=b"commit":
            raise IndexDenied("INVALID_COMMIT")
        result={}
        data=self.read(["ls-tree","-r","-z",commit],MAX_TREE_BYTES)
        for row in data.split(b"\0"):
            if not row:
                continue
            meta,path=row.split(b"\t",1)
            mode,typ,oid=meta.split()
            # Never dereference tracked symlinks or submodules.
            if mode not in (b"100644",b"100755") or typ!=b"blob" or not path.endswith(b".py"):
                continue
            sha=oid.decode("ascii")
            if not SHA.fullmatch(sha):
                raise IndexDenied("INVALID_OBJECT")
            result[path]=sha
            if len(result)>MAX_FILES:
                raise IndexDenied("INDEX_LIMIT")
        return result
    def blob(self, oid, remaining):
        size=int(self.read(["cat-file","-s",oid],32))
        if size<0 or size>min(MAX_FILE_BYTES,remaining):
            raise IndexDenied("INDEX_LIMIT")
        data=self.read(["cat-file","blob",oid],size)
        if len(data)!=size:
            raise IndexDenied("GIT_OBJECT_UNAVAILABLE")
        return data

def name_of(node):
    # Static spelling only; do not evaluate an expression or infer runtime targets.
    parts=[]
    while isinstance(node,ast.Attribute):
        parts.append(node.attr)
        node=node.value
    if not isinstance(node,ast.Name):
        return None
    return ".".join([node.id,*reversed(parts)])

def analyze(path, data):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            root=ast.parse(data)
    except (SyntaxError,ValueError,UnicodeError,RecursionError):
        raise IndexDenied("INVALID_PYTHON") from None
    pid=digest(path)
    counts=dict(classes=0,functions=0,imports=0,calls=0)
    rel=[]
    stack=[(root,pid)]
    nodes=0
    while stack:
        node,parent=stack.pop()
        nodes+=1
        if nodes>MAX_NODES:
            raise IndexDenied("INDEX_LIMIT")
        new_parent=parent
        kind=None
        target=None
        if isinstance(node,ast.ClassDef):
            kind="class"; counts["classes"]+=1; target=node.name
        elif isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
            kind="function"; counts["functions"]+=1; target=node.name
        elif isinstance(node,(ast.Import,ast.ImportFrom)):
            kind="import"; counts["imports"]+=1
        elif isinstance(node,ast.Call):
            kind="call"; counts["calls"]+=1; target=name_of(node.func)
        if kind:
            line=node.lineno
            rid=digest(f"{pid}:{kind}:{line}:{node.col_offset}")
            item={"id":rid,"parent_id":parent,"kind":kind,"line":line}
            if target is not None:
                item["target_id"]=digest(target)
            if kind=="import":
                prefix=("."*node.level+(node.module or "")+":") if isinstance(node,ast.ImportFrom) else ""
                item["target_ids"]=[digest(prefix+a.name) for a in node.names]
            if kind=="call":
                item["resolution"]="unresolved_static_syntax" if target else "unresolved_dynamic_expression"
            rel.append(item)
            if kind in ("class","function"):
                new_parent=rid
        stack.extend((child,new_parent) for child in reversed(list(ast.iter_child_nodes(node))))
    return {"path_id":pid,"sha256":digest(data),"counts":counts,
            "relationships":rel,"call_resolution":"unresolved_static_syntax"}

def build(repo, commit, previous=None):
    g=GitSnapshot(repo)
    current=g.tree(commit)
    old=g.tree(previous) if previous else {}
    added=current.keys()-old.keys()
    removed=old.keys()-current.keys()
    modified={p for p in current.keys()&old.keys() if current[p]!=old[p]}
    unchanged=current.keys()&old.keys()-modified
    files=[]
    remaining=MAX_TOTAL_BYTES
    relations=0
    for path in sorted(added|modified):
        data=g.blob(current[path],remaining)
        remaining-=len(data)
        row=analyze(path,data)
        relations+=len(row["relationships"])
        if relations>MAX_RELATIONS or time.monotonic()>g.deadline:
            raise IndexDenied("INDEX_LIMIT")
        files.append(row)
    return {"schema":"omega.committed-python-index.v1","commit":commit,"previous":previous,
            "changes":{"added":len(added),"modified":len(modified),"removed":len(removed),"unchanged":len(unchanged)},
            "files":files,"removed":sorted(digest(p) for p in removed),
            "source_executed":False,"raw_source_included":False,"production_accepted":False}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",required=True)
    parser.add_argument("--commit",required=True)
    parser.add_argument("--previous")
    args=parser.parse_args()
    try:
        report=build(args.repo,args.commit,args.previous)
        print(json.dumps(report,ensure_ascii=True,separators=(",",":")))
    except IndexDenied as exc:
        print(str(exc),file=sys.stderr)
        return 2
    except (OSError,ValueError,subprocess.SubprocessError,MemoryError,RecursionError):
        print("INDEX_UNAVAILABLE",file=sys.stderr)
        return 2
    return 0

if __name__=="__main__":
    raise SystemExit(main())
