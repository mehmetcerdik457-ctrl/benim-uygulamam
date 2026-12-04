"""Offline BM25 and cosine search over an operator-approved set of embeddings."""

import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

from backend.retrieval import (
    DIGEST, ELIGIBLE_SOURCES, LEVELS, MAX_LINES, MAX_QUERY_CHARS, LocalRetrieval, RetrievalDenied,
    _citation, _identity, _private_database, _source_path, _unique_object,
)

MAX_VECTORS = 256
MAX_DIMENSION = 2048
MAX_SCOPE_BYTES = 128 * 1024
MAX_VECTOR_BYTES = 8 * 1024 * 1024
CANDIDATES = 25
RRF_OFFSET = 60
DOCUMENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,127}")
REVISION = re.compile(r"[a-f0-9]{40}")


def _pinned_json(path, expected, limit):
    if not isinstance(expected, str) or not DIGEST.fullmatch(expected):
        raise RetrievalDenied("invalid approved SHA-256")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= limit:
            raise RetrievalDenied("invalid local evidence file")
        data = handle.read(limit + 1)
    if len(data) > limit or hashlib.sha256(data).hexdigest() != expected:
        raise RetrievalDenied("approved evidence checksum mismatch")
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object)
    except (ValueError, RecursionError):
        raise RetrievalDenied("invalid evidence JSON") from None


def _object(value, keys, error):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise RetrievalDenied(error)
    return value


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _scope_index(scope, query, owner_id, clearance):
    _object(scope, ("schema", "query_sha256", "vector_bundle_sha256", "owner_id", "clearance", "documents"),
            "invalid hybrid scope")
    if (scope["schema"] != "omega.hybrid-scope.v1" or scope["owner_id"] != owner_id
            or scope["clearance"] != clearance or not _matches(DIGEST, scope["vector_bundle_sha256"])):
        raise RetrievalDenied("hybrid scope does not match the operator selection")
    try:
        query_digest = hashlib.sha256(query.encode("utf-8")).hexdigest()
    except (AttributeError, UnicodeError):
        raise RetrievalDenied("invalid approved query") from None
    if scope["query_sha256"] != query_digest:
        raise RetrievalDenied("hybrid query checksum mismatch")
    documents = scope["documents"]
    if not isinstance(documents, list) or not 1 <= len(documents) <= MAX_VECTORS:
        raise RetrievalDenied("hybrid scope inventory limit exceeded")
    identities = {}
    lines = set()
    for entry in documents:
        _object(entry, ("id", "path", "line", "revision", "text_sha256"), "invalid hybrid citation")
        _source_path(entry["path"])
        if (not _matches(DOCUMENT_ID, entry["id"]) or type(entry["line"]) is not int
                or not 1 <= entry["line"] <= MAX_LINES
                or not _matches(DIGEST, entry["revision"]) or not _matches(DIGEST, entry["text_sha256"])):
            raise RetrievalDenied("invalid hybrid citation")
        key = entry["path"], entry["line"]
        if entry["id"] in identities or key in lines:
            raise RetrievalDenied("duplicate hybrid citation")
        lines.add(key)
        identities[entry["id"]] = entry
    return identities


def _vector(raw, dimension):
    if not isinstance(raw, list) or len(raw) != dimension or any(
        type(value) not in (int, float) or not -1.001 <= value <= 1.001 for value in raw
    ):
        raise RetrievalDenied("invalid embedding coordinates")
    norm = math.sqrt(math.fsum(value * value for value in raw))
    if not math.isclose(norm, 1.0, rel_tol=0, abs_tol=0.002):
        raise RetrievalDenied("embedding must be L2-normalized")
    return tuple(value / norm for value in raw)


def _embeddings(bundle, approved):
    _object(bundle, ("schema", "model", "documents", "query"), "invalid vector bundle")
    if bundle["schema"] != "omega.vector-bundle.v1":
        raise RetrievalDenied("unsupported vector bundle")
    model = _object(bundle["model"], ("id", "revision", "dimension", "normalization"),
                    "invalid embedding model identity")
    dim = model["dimension"]
    if (not _matches(MODEL_ID, model["id"]) or not _matches(REVISION, model["revision"])
            or type(dim) is not int or not 1 <= dim <= MAX_DIMENSION or model["normalization"] != "l2"):
        raise RetrievalDenied("invalid embedding model identity")
    query = _object(bundle["query"], ("vector",), "invalid query vector")
    documents = bundle["documents"]
    if not isinstance(documents, list) or len(documents) != len(approved):
        raise RetrievalDenied("vector inventory does not match approved scope")
    vectors = {}
    for entry in documents:
        _object(entry, ("id", "vector"), "invalid document vector")
        key = entry["id"]
        if not isinstance(key, str) or key not in approved or key in vectors:
            raise RetrievalDenied("unknown or duplicate vector identifier")
        vectors[key] = _vector(entry["vector"], dim)
    return model, _vector(query["vector"], dim), vectors


def _semantic(index, approved, vectors, query_vector, owner_id, clearance, now):
    rows = index.db.execute(f"""
        WITH eligible AS MATERIALIZED ({ELIGIBLE_SOURCES}),
        approved AS (
            SELECT json_extract(value, '$.id') AS id, json_extract(value, '$.path') AS path,
                   json_extract(value, '$.line') AS line, json_extract(value, '$.revision') AS revision
            FROM json_each(?)
        )
        SELECT a.id, e.path, l.line, l.body, e.checksum, e.verified_at
        FROM approved a
        JOIN eligible e ON e.path=a.path AND e.checksum=a.revision
        JOIN knowledge_lines l ON l.source_id=e.source_id AND l.line=a.line
    """, (owner_id, owner_id, clearance, now, now, json.dumps(list(approved.values()))))
    ranked = []
    for identifier, *row in rows:
        citation = _citation(*row)
        text_digest = hashlib.sha256(citation["text"].encode("utf-8")).hexdigest()
        if text_digest != approved[identifier]["text_sha256"]:
            raise RetrievalDenied("approved citation text checksum mismatch")
        cosine = math.fsum(a * b for a, b in zip(query_vector, vectors[identifier], strict=True))
        ranked.append((max(-1.0, min(1.0, cosine)), citation))
    ranked.sort(key=lambda item: (-item[0], item[1]["path"], item[1]["line"]))
    return [(citation, cosine) for cosine, citation in ranked]


def _citation_key(citation):
    return citation["path"], citation["line"], citation["revision"]


def _fuse(lexical, semantic, limit):
    combined = {}
    for channel, ranked in (("bm25", [(citation, None) for citation in lexical]), ("semantic", semantic)):
        for rank, (citation, cosine) in enumerate(ranked, 1):
            key = _citation_key(citation)
            entry = combined.setdefault(key, {
                **citation, "ranking": {"bm25": None, "semantic": None, "cosine": None, "rrf": 0.0},
            })
            entry["ranking"][channel] = rank
            if cosine is not None:
                entry["ranking"]["cosine"] = round(cosine, 8)
            entry["ranking"]["rrf"] += 1.0 / (RRF_OFFSET + rank)
    return sorted(combined.values(), key=lambda row: (-row["ranking"]["rrf"], row["path"], row["line"]))[:limit]


def search(index, query, *, owner_id, clearance, scope_path, scope_sha256, vector_path, limit=10):
    _identity(owner_id, clearance)
    if (type(limit) is not int or not 1 <= limit <= CANDIDATES or not isinstance(query, str)
            or not 1 <= len(query) <= MAX_QUERY_CHARS):
        raise RetrievalDenied("invalid hybrid search parameters")
    scope = _pinned_json(scope_path, scope_sha256, MAX_SCOPE_BYTES)
    approved = _scope_index(scope, query, owner_id, clearance)
    bundle = _pinned_json(vector_path, scope["vector_bundle_sha256"], MAX_VECTOR_BYTES)
    model, query_vector, vectors = _embeddings(bundle, approved)
    now = index._now()
    # The two ranking passes must see the same access policy and index revision.
    index.db.execute("SAVEPOINT omega_hybrid_read")
    try:
        semantic = _semantic(index, approved, vectors, query_vector, owner_id, clearance, now)
        active = [_citation_key(citation) for citation, _ in semantic]
        lexical = index._search_at(query, owner_id, clearance, CANDIDATES, now, approved=active)
    finally:
        index.db.execute("RELEASE omega_hybrid_read")
    return {"schema": "omega.hybrid-search.v1", "model": model,
            "results": _fuse(lexical, semantic[:CANDIDATES], limit)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--owner-id", required=True)
    parser.add_argument("--clearance", choices=LEVELS, required=True)
    parser.add_argument("--scope", type=Path, required=True)
    parser.add_argument("--scope-sha256", required=True)
    parser.add_argument("--vectors", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("query")
    args = parser.parse_args()
    try:
        with closing(_private_database(args.db, action="search")) as db:
            result = search(LocalRetrieval(db, read_only=True), args.query, owner_id=args.owner_id,
                            clearance=args.clearance, scope_path=args.scope, scope_sha256=args.scope_sha256,
                            vector_path=args.vectors, limit=args.limit)
    except RetrievalDenied as error:
        parser.exit(2, f"{error}\n")
    except (OSError, sqlite3.Error, UnicodeError):
        parser.exit(2, "private index or approved local evidence unavailable\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
