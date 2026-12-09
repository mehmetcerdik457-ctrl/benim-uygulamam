#!/usr/bin/env python3
"""Read-only bounded committed Python index and polyglot file classification.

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
    def tree(self, commit, *, python_only=True, include_mode=False):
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
            if (mode not in (b"100644",b"100755") or typ!=b"blob"
                    or (python_only and not path.endswith(b".py"))):
                continue
            sha=oid.decode("ascii")
            if not SHA.fullmatch(sha):
                raise IndexDenied("INVALID_OBJECT")
            result[path]=(sha, mode.decode("ascii")) if include_mode else sha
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

# Names and suffixes only, never permit these categories to authorize content reads.
LANGUAGE_SUFFIXES = {
    "PYTHON": {b".py", b".pyw", b".pyi"},
    "JAVASCRIPT": {b".js", b".mjs", b".cjs", b".jsx"},
    "TYPESCRIPT": {b".ts", b".tsx", b".cts", b".mts"},
    "CPP": {b".cc", b".cpp", b".cxx", b".c++", b".hpp", b".hh", b".hxx"},
    "SHELL": {b".sh", b".bash", b".zsh", b".fish", b".ksh"},
    "CONFIG": {b".yml", b".yaml", b".toml", b".ini", b".cfg", b".conf", b".env", b".properties"},
    "STRUCTURED_JSON": {b".json", b".jsonl", b".ndjson"},
    "SQL": {b".sql"},
    "JAVA": {b".java"},
    "KOTLIN": {b".kt", b".kts"},
    "MARKUP": {b".html", b".htm", b".md", b".mdx"},
}
SUFFIX_KIND = {ext: lang for lang, exts in LANGUAGE_SUFFIXES.items() for ext in exts}
CONFIG_NAMES = {b".editorconfig", b".gitignore", b".gitattributes", b".dockerignore",
                b".npmrc", b".prettierrc", b".eslintrc", b"makefile", b"gnumakefile",
                b"package.json", b"tsconfig.json", b"jsconfig.json", b"dockerfile",
                b"cmakelists.txt", b"requirements.txt"}


def classify_path(path: bytes) -> str:
    base = path.rsplit(b"/", 1)[-1].lower()
    if (base in CONFIG_NAMES or base.startswith((b".env.", b"dockerfile.", b"tsconfig."))
            or base.endswith(b".dockerfile")):
        return "CONFIG"
    stem, sep, ext = base.rpartition(b".")
    if not sep or not stem:
        return "UNKNOWN"
    if ext == b"h":
        return "AMBIGUOUS_HEADER"  # C and C++ cannot be distinguished by this suffix.
    return SUFFIX_KIND.get(b"." + ext, "UNKNOWN")


def classify_snapshot(repo, commit, previous=None):
    g = GitSnapshot(repo)
    current = g.tree(commit, python_only=False)
    prior = g.tree(previous, python_only=False) if previous else {}
    counts = {}
    rows = []
    for path, oid in sorted(current.items()):
        kind = classify_path(path)
        status = "ADDED" if path not in prior else "UNCHANGED" if oid == prior[path] else "MODIFIED"
        counts[kind] = counts.get(kind, 0) + 1
        rows.append({"path_id": digest(path), "category": kind, "change": status})
    removed = [{"path_id": digest(p), "category": classify_path(p)}
               for p in sorted(prior.keys() - current.keys())]
    return {"schema": "omega.committed-file-classification.v1", "commit": commit, "previous": previous,
            "method": "committed_path_suffix_only", "counts": counts, "files": rows, "removed": removed,
            "file_contents_read": False, "source_executed": False, "production_accepted": False}


def checksum_snapshot(repo, commit, previous, paths, *, hash_content=False):
    """Hash only explicitly scoped regular Git files, never worktree paths."""
    if not 0 < len(paths) <= 128 or len(set(paths)) != len(paths):
        raise IndexDenied("CHECKSUM_SCOPE_REQUIRED")
    names = [os.fsencode(name) for name in paths]
    if any(len(name) > 1024 or re.search(rb"[\x00-\x1f\x7f*?\[\]\\]", name)
           or any(part in (b"", b".", b"..") for part in name.split(b"/")) for name in names):
        raise IndexDenied("CHECKSUM_SCOPE_INVALID")

    g = GitSnapshot(repo)
    current = g.tree(commit, python_only=False, include_mode=True)
    prior = g.tree(previous, python_only=False, include_mode=True) if previous else {}
    if any(name not in current and name not in prior for name in names):
        raise IndexDenied("CHECKSUM_PATH_UNAVAILABLE")

    def stable_hash(record):
        return digest(json.dumps(record, ensure_ascii=True, sort_keys=True, separators=(",", ":")))

    def metadata(name, entry):
        if entry is None:
            return None
        oid, mode = entry
        size = int(g.read(["cat-file", "-s", oid], 32))
        if size < 0:
            raise IndexDenied("GIT_OBJECT_UNAVAILABLE")
        return {"path_id": digest(name), "git_blob_id": oid, "git_mode": mode, "size_bytes": size}

    rows = []
    remaining = MAX_TOTAL_BYTES
    for name in sorted(names):
        now, old = current.get(name), prior.get(name)
        current_meta = metadata(name, now)
        previous_meta = metadata(name, old)
        checksum = None
        if hash_content and now is not None:
            data = g.blob(now[0], remaining)
            remaining -= len(data)
            checksum = digest(data)
        change = ("REMOVED" if now is None else "ADDED" if old is None
                  else "UNCHANGED" if now == old else "MODIFIED")
        rows.append({"path_id": digest(name), "change": change,
                     "size_bytes": current_meta["size_bytes"] if current_meta else None,
                     "metadata_sha256": stable_hash(current_meta) if current_meta else None,
                     "previous_metadata_sha256": stable_hash(previous_meta) if previous_meta else None,
                     "content_sha256": checksum})
    report = {"schema": "omega.scoped-git-checksums.v1", "commit": commit, "previous": previous,
              "files": rows, "file_contents_read": any(r["content_sha256"] for r in rows),
              "source_executed": False, "production_accepted": False}
    return {**report, "index_sha256": stable_hash(report)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",required=True)
    parser.add_argument("--commit",required=True)
    parser.add_argument("--previous")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--classify", action="store_true", help="classify tracked file names without reading blobs")
    modes.add_argument("--checksums", action="store_true", help="index explicitly scoped Git files")
    parser.add_argument("--include-path", action="append", default=[], help="exact regular Git file path")
    parser.add_argument("--hash-content", action="store_true", help="opt in to reading scoped Git blobs")
    args=parser.parse_args()
    if not args.checksums and (args.include_path or args.hash_content):
        parser.error("--include-path and --hash-content require --checksums")
    try:
        if args.checksums:
            report = checksum_snapshot(args.repo, args.commit, args.previous, args.include_path,
                                       hash_content=args.hash_content)
        else:
            report=(classify_snapshot if args.classify else build)(args.repo,args.commit,args.previous)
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
