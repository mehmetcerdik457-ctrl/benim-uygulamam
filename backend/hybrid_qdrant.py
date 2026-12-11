"""Opt-in hybrid search over approved public/internal documents on one machine."""
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import re
import stat
from uuid import UUID, uuid4

from backend.hybrid_embedding import DIMENSIONS, E5Embedding, MODEL_ID
from backend.retrieval import (
    LEVELS, MAX_QUERY_CHARS, RetrievalDenied, _bm25_score, _check_indexable_text,
    MAX_DOCUMENT_BYTES, _citation, _document_lines, _identity, _source_path,
    _terms, _unique_object,
)

MAX_SOURCE_LINES = 64
MAX_OWNER_LINES = 2048
MAX_OWNER_QUEUE = 4096
COLLECTION = "omega_e5_int8_v1"
SCHEMA = "omega_hybrid_v1"
ROLE_NAME = re.compile(r"[a-z_][a-z0-9_]{0,62}")
LOCK_NAMESPACE = 1937611374
TABLES = ("sources", "lines", "retired_vectors")

DDL = """
CREATE SCHEMA IF NOT EXISTS omega_hybrid_v1;
CREATE TABLE IF NOT EXISTS omega_hybrid_v1.sources (
    owner_id text NOT NULL CHECK (owner_id ~ '^[0-9a-f]{64}$'),
    path text NOT NULL,
    revision text NOT NULL CHECK (revision ~ '^[0-9a-f]{64}$'),
    access_level text NOT NULL CHECK (access_level IN ('public', 'internal')),
    verified_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    vector_ready boolean NOT NULL DEFAULT false,
    PRIMARY KEY (owner_id, path)
);
CREATE TABLE IF NOT EXISTS omega_hybrid_v1.lines (
    owner_id text NOT NULL,
    path text NOT NULL,
    line integer NOT NULL CHECK (line > 0),
    body text NOT NULL,
    vector_id uuid NOT NULL UNIQUE,
    PRIMARY KEY (owner_id, path, line),
    FOREIGN KEY (owner_id, path) REFERENCES omega_hybrid_v1.sources ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS omega_hybrid_v1.retired_vectors (
    owner_id text NOT NULL CHECK (owner_id ~ '^[0-9a-f]{64}$'),
    vector_id uuid PRIMARY KEY
);
"""


def _read_approved_file(root, path, checksum):
    source = _source_path(path)
    _check_indexable_text(path)
    if not isinstance(checksum, str) or not re.fullmatch(r"[0-9a-f]{64}", checksum):
        raise RetrievalDenied("invalid approved source checksum")
    root = Path(root)
    if not root.is_absolute() or root == Path("/") or ".." in root.parts:
        raise RetrievalDenied("explicit absolute document directory required")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        directory = os.open("/", directory_flags)
        try:
            for part in (*root.parts[1:], *source.parts[:-1]):
                child = os.open(part, directory_flags, dir_fd=directory)
                os.close(directory)
                directory = child
            fd = os.open(source.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, "rb") as handle:
                info = os.fstat(handle.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 1 <= info.st_size <= MAX_DOCUMENT_BYTES:
                    raise RetrievalDenied("invalid approved source type or size")
                data = handle.read(MAX_DOCUMENT_BYTES + 1)
        finally:
            os.close(directory)
    except OSError:
        raise RetrievalDenied("approved source unavailable") from None
    if len(data) > MAX_DOCUMENT_BYTES or hashlib.sha256(data).hexdigest() != checksum:
        raise RetrievalDenied("approved source checksum mismatch")
    return data


def _local_config(config):
    expected = {"host", "port", "dbname", "user", "password"}
    if type(config) is not dict or set(config) != expected:
        raise RetrievalDenied("explicit local PostgreSQL configuration required")
    if config["host"] not in ("127.0.0.1", "::1") or type(config["port"]) is not int:
        raise RetrievalDenied("explicit local PostgreSQL configuration required")
    if not 1 <= config["port"] <= 65535:
        raise RetrievalDenied("invalid PostgreSQL port")
    for name in ("dbname", "user"):
        if not isinstance(config[name], str) or not ROLE_NAME.fullmatch(config[name]):
            raise RetrievalDenied("invalid PostgreSQL identity")
    password = config["password"]
    if not isinstance(password, str) or not 1 <= len(password) <= 256 or "\0" in password:
        raise RetrievalDenied("explicit PostgreSQL password required")
    return dict(config)


def _connect(config):
    if os.environ.get("PGSERVICE"):
        raise RetrievalDenied("PostgreSQL service discovery must be disabled")
    import psycopg

    try:
        return psycopg.connect(
            **config, hostaddr=config["host"], sslmode="disable", gssencmode="disable",
            passfile="/dev/null", connect_timeout=3,
            options="-c statement_timeout=5000 -c lock_timeout=5000",
        )
    except psycopg.Error:
        raise RetrievalDenied("local PostgreSQL unavailable") from None


def migrate(config, runtime_role):
    """Explicit administrator step. Runtime must be a restricted existing role."""
    from psycopg import Error

    try:
        _migrate(config, runtime_role)
    except Error:
        raise RetrievalDenied("hybrid database migration unavailable") from None


def _migrate(config, runtime_role):
    from psycopg import sql

    config = _local_config(config)
    if not isinstance(runtime_role, str) or not ROLE_NAME.fullmatch(runtime_role):
        raise RetrievalDenied("invalid runtime role")
    app = sql.Identifier(runtime_role)
    with _connect(config) as db:
        report = db.execute(
            "SELECT rolsuper, rolinherit, rolcreaterole, rolcreatedb, rolbypassrls "
            "FROM pg_roles WHERE rolname=%s AND rolcanlogin",
            (runtime_role,),
        ).fetchone()
        if (
            report is None or any(report) or runtime_role == config["user"]
            or db.execute(
                "SELECT exists(SELECT 1 FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname=%s))",
                (runtime_role,),
            ).fetchone()[0]
        ):
            raise RetrievalDenied("runtime role must be restricted and have NOINHERIT")
        db.execute(DDL)
        db.execute(sql.SQL("GRANT UPDATE (vector_ready) ON omega_hybrid_v1.sources TO {}").format(app))
        db.execute(sql.SQL("REVOKE ALL ON SCHEMA omega_hybrid_v1 FROM PUBLIC"))
        db.execute(sql.SQL("GRANT USAGE ON SCHEMA omega_hybrid_v1 TO {}").format(app))
        for table_name in TABLES:
            table = sql.Identifier(SCHEMA, table_name)
            db.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
            db.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
            db.execute(sql.SQL("DROP POLICY IF EXISTS trusted_owner ON {}").format(table))
            db.execute(sql.SQL(
                "CREATE POLICY trusted_owner ON {} TO {} "
                "USING (owner_id = current_setting('omega.owner_id', true)) "
                "WITH CHECK (owner_id = current_setting('omega.owner_id', true))"
            ).format(table, app))
            db.execute(sql.SQL("REVOKE ALL ON {} FROM PUBLIC").format(table))
            db.execute(sql.SQL("GRANT SELECT, INSERT, DELETE ON {} TO {}").format(table, app))


class QdrantVectors:
    """Direct bounded HTTP to a single explicit loopback Qdrant service."""

    def __init__(self, port, *, host="127.0.0.1"):
        if type(port) is not int or not 1 <= port <= 65535 or host not in ("127.0.0.1", "::1"):
            raise RetrievalDenied("explicit local Qdrant port required")
        self.host = host
        self.port = port

    def _request(self, method, suffix="", data=None, *, missing=False):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=5)
        try:
            body = None if data is None else json.dumps(data, allow_nan=False, separators=(",", ":"))
            if body is not None and len(body) > 2_000_000:
                raise RetrievalDenied("vector request exceeds size limit")
            conn.request(method, f"/collections/{COLLECTION}{suffix}", body, {
                "Content-Type": "application/json", "Accept": "application/json",
            })
            response = conn.getresponse()
            if missing and response.status == 404:
                return None
            if response.status != 200:
                raise RetrievalDenied("local vector service rejected request")
            payload = response.read(1_000_001)
            if len(payload) > 1_000_000:
                raise RetrievalDenied("vector response exceeds size limit")
            report = json.loads(payload, object_pairs_hook=_unique_object)
            if not isinstance(report, dict) or report.get("status") != "ok":
                raise RetrievalDenied("invalid vector service response")
            return report["result"]
        except (OSError, http.client.HTTPException, UnicodeError, ValueError, KeyError, RecursionError):
            raise RetrievalDenied("local vector service unavailable") from None
        finally:
            conn.close()

    def prepare(self):
        report = self._request("GET", missing=True)
        if report is None:
            self._request("PUT", data={"vectors": {"size": DIMENSIONS, "distance": "Cosine"}})
            report = self._request("GET")
        try:
            vectors = report["config"]["params"]["vectors"]
        except (KeyError, TypeError):
            raise RetrievalDenied("invalid vector collection configuration") from None
        if not isinstance(vectors, dict) or vectors.get("size") != DIMENSIONS or vectors.get("distance") != "Cosine":
            raise RetrievalDenied("incompatible local vector collection")

    def upsert(self, points):
        for start in range(0, len(points), 64):
            rows = [{"id": str(point_id), "vector": vector} for point_id, vector in points[start:start+64]]
            result = self._request("PUT", "/points?wait=true", {"points": rows})
            if not isinstance(result, dict) or result.get("status") != "completed":
                raise RetrievalDenied("vector write not confirmed")

    def discard(self, ids):
        for start in range(0, len(ids), 128):
            result = self._request("POST", "/points/delete?wait=true", {
                "points": [str(vector_id) for vector_id in ids[start:start+128]],
            })
            if not isinstance(result, dict) or result.get("status") != "completed":
                raise RetrievalDenied("vector removal not confirmed")

    def search(self, vector, ids, limit):
        result = self._request("POST", "/points/query", {
            "query": vector, "limit": limit, "with_payload": False, "with_vector": False,
            "filter": {"must": [{"has_id": [str(point_id) for point_id in ids]}]},
            "params": {"exact": True},
        })
        try:
            points = result["points"]
            if not isinstance(points, list) or len(points) > limit:
                raise ValueError()
            return [UUID(point["id"]) for point in points]
        except (KeyError, TypeError, ValueError):
            raise RetrievalDenied("invalid vector match identifiers") from None


def _vector(embedder, text, *, query):
    vector = embedder.embed(text, query=query)
    if (
        type(vector) is not list or len(vector) != DIMENSIONS
        or any(type(value) not in (float, int) or not math.isfinite(value) or abs(value) > 1.001 for value in vector)
        or not 0.99 <= math.fsum(value * value for value in vector) <= 1.01
    ):
        raise RetrievalDenied("invalid normalized embedding")
    return vector


class HybridRetrieval:
    """The local caller authorizes owner scope. PostgreSQL independently applies RLS."""

    def __init__(self, config, vectors, embedder):
        self.config = _local_config(config)
        self.vectors = vectors
        self.embedder = embedder
        if embedder.model_id != MODEL_ID or embedder.dimensions != DIMENSIONS:
            raise RetrievalDenied("unexpected local embedding model")

    @contextmanager
    def _owner_db(self, owner, clearance):
        _identity(owner, clearance)
        import psycopg

        try:
            with _connect(self.config) as db:
                valid = db.execute(
                    "SELECT NOT (rolsuper OR rolbypassrls OR rolinherit OR rolcreaterole OR rolcreatedb) "
                    "AND NOT EXISTS (SELECT 1 FROM pg_auth_members WHERE member=pg_roles.oid) "
                    "FROM pg_roles WHERE rolname=current_user"
                ).fetchone()
                controls = db.execute(
                    "SELECT count(*)=3 AND bool_and(relrowsecurity AND relforcerowsecurity "
                    "AND relowner<>(SELECT oid FROM pg_roles WHERE rolname=current_user)) FROM pg_class "
                    "WHERE relnamespace='omega_hybrid_v1'::regnamespace AND relname=ANY(%s)",
                    (list(TABLES),),
                ).fetchone()
                policies = db.execute(
                    "SELECT policyname, roles, cmd, qual, with_check FROM pg_policies "
                    "WHERE schemaname=%s AND tablename=ANY(%s)",
                    (SCHEMA, list(TABLES)),
                ).fetchall()
                restriction = "(owner_id = current_setting('omega.owner_id'::text, true))"
                expected_policy = ("trusted_owner", [self.config["user"]], "ALL", restriction, restriction)
                if valid != (True,) or controls != (True,) or policies != [expected_policy] * len(TABLES):
                    raise RetrievalDenied("restricted PostgreSQL owner policy required")
                db.execute("SELECT set_config('omega.owner_id', %s, true)", (owner,))
                db.execute("SELECT pg_advisory_xact_lock(%s, hashtext(%s))", (LOCK_NAMESPACE, owner))
                yield db
        except psycopg.Error:
            raise RetrievalDenied("canonical document index unavailable") from None

    def _retire(self, db, owner, path):
        db.execute(
            "INSERT INTO omega_hybrid_v1.retired_vectors SELECT owner_id, vector_id "
            "FROM omega_hybrid_v1.lines WHERE owner_id=%s AND path=%s", (owner, path),
        )
        db.execute("DELETE FROM omega_hybrid_v1.sources WHERE owner_id=%s AND path=%s", (owner, path))

    def _cleanup(self, db, owner):
        rows = db.execute(
            "SELECT vector_id FROM omega_hybrid_v1.retired_vectors WHERE owner_id=%s ORDER BY vector_id LIMIT 256",
            (owner,),
        ).fetchall()
        ids = [row[0] for row in rows]
        self.vectors.discard(ids)
        if ids:
            db.execute(
                "DELETE FROM omega_hybrid_v1.retired_vectors WHERE owner_id=%s AND vector_id=ANY(%s)",
                (owner, ids),
            )
        return db.execute(
            "SELECT EXISTS (SELECT 1 FROM omega_hybrid_v1.retired_vectors WHERE owner_id=%s)",
            (owner,),
        ).fetchone()[0]

    def ingest(self, path, data, *, owner_id, clearance, access_level, retention_days=30):
        _identity(owner_id, clearance)
        _identity(owner_id, access_level)
        _source_path(path)
        _check_indexable_text(path)
        if LEVELS.index(access_level) > LEVELS.index(clearance):
            raise RetrievalDenied("document classification exceeds clearance")
        if type(retention_days) is not int or not 1 <= retention_days <= 365:
            raise RetrievalDenied("invalid document retention")
        lines = [(line, body, uuid4()) for line, body, text in _document_lines(path, data, "document") if text.strip()]
        if not 1 <= len(lines) <= MAX_SOURCE_LINES:
            raise RetrievalDenied("hybrid document line limit exceeded")
        points = [(point, _vector(self.embedder, text, query=False)) for _, text, point in lines]
        revision = hashlib.sha256(data).hexdigest()
        self.vectors.prepare()
        with self._owner_db(owner_id, clearance) as db:
            previous = db.execute(
                "SELECT access_level FROM omega_hybrid_v1.sources WHERE owner_id=%s AND path=%s", (owner_id, path),
            ).fetchone()
            if previous and previous != (access_level,):
                raise RetrievalDenied("document access classification is immutable")
            total, queued = db.execute(
                "SELECT (SELECT count(*) FROM omega_hybrid_v1.lines WHERE owner_id=%s AND path<>%s), "
                "(SELECT count(*) FROM omega_hybrid_v1.retired_vectors WHERE owner_id=%s)",
                (owner_id, path, owner_id),
            ).fetchone()
            if total + len(lines) > MAX_OWNER_LINES or queued > MAX_OWNER_QUEUE - MAX_SOURCE_LINES:
                raise RetrievalDenied("hybrid owner capacity exceeded")
            self._retire(db, owner_id, path)
            db.execute(
                "INSERT INTO omega_hybrid_v1.sources (owner_id,path,revision,access_level,verified_at,expires_at) "
                "VALUES (%s,%s,%s,%s,now(),now()+%s*interval '1 day')",
                (owner_id, path, revision, access_level, retention_days),
            )
            with db.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO omega_hybrid_v1.lines VALUES (%s,%s,%s,%s,%s)",
                    [(owner_id, path, line, text, point) for line, text, point in lines],
                )
        with self._owner_db(owner_id, clearance) as db:
            # A concurrent replacement may already have retired this revision.
            active = db.execute(
                "SELECT vector_id FROM omega_hybrid_v1.lines WHERE owner_id=%s AND path=%s", (owner_id, path),
            ).fetchall()
            if {row[0] for row in active} != {point_id for point_id, _ in points}:
                raise RetrievalDenied("document changed during indexing")
            self.vectors.upsert(points)
            db.execute(
                "UPDATE omega_hybrid_v1.sources SET vector_ready=true WHERE owner_id=%s AND path=%s",
                (owner_id, path),
            )
        try:
            with self._owner_db(owner_id, clearance) as db:
                cleanup_pending = self._cleanup(db, owner_id)
        except RetrievalDenied:
            cleanup_pending = True
        return {"revision": revision, "lines": len(lines), "model": MODEL_ID,
                "vector_cleanup_pending": cleanup_pending}

    def forget(self, path, *, owner_id, clearance):
        _source_path(path)
        with self._owner_db(owner_id, clearance) as db:
            previous = db.execute(
                "SELECT access_level FROM omega_hybrid_v1.sources WHERE owner_id=%s AND path=%s",
                (owner_id, path),
            ).fetchone()
            forgotten = bool(previous and LEVELS.index(previous[0]) <= LEVELS.index(clearance))
            if forgotten:
                self._retire(db, owner_id, path)
        try:
            with self._owner_db(owner_id, clearance) as db:
                cleanup_pending = self._cleanup(db, owner_id)
        except RetrievalDenied:
            cleanup_pending = True
        return {"forgotten": forgotten, "vector_cleanup_pending": cleanup_pending}

    def search(self, query, *, owner_id, clearance, limit=10):
        _identity(owner_id, clearance)
        if not isinstance(query, str) or not 1 <= len(query) <= MAX_QUERY_CHARS or type(limit) is not int or not 1 <= limit <= 25:
            raise RetrievalDenied("invalid hybrid search parameters")
        _check_indexable_text(query)
        terms = set(_terms(query))
        if not 1 <= len(terms) <= 24:
            raise RetrievalDenied("hybrid search term limit exceeded")
        query_vector = _vector(self.embedder, query, query=True)
        with self._owner_db(owner_id, clearance) as db:
            rows = db.execute(
                "SELECT l.vector_id,s.path,l.line,l.body,s.revision,s.verified_at "
                "FROM omega_hybrid_v1.lines l JOIN omega_hybrid_v1.sources s USING(owner_id,path) "
                "WHERE s.owner_id=%s AND s.vector_ready AND s.verified_at<=now() AND s.expires_at>now() "
                "AND (s.access_level='public' OR %s='internal') "
                "ORDER BY s.path COLLATE \"C\",l.line LIMIT %s",
                (owner_id, clearance, MAX_OWNER_LINES + 1),
            ).fetchall()
            if not rows:
                return []
            if len(rows) > MAX_OWNER_LINES:
                raise RetrievalDenied("hybrid owner capacity exceeded")
            ids = {row[0]: row for row in rows}
            semantic = self.vectors.search(query_vector, list(ids), min(max(limit * 3, 25), len(ids)))
            frequencies = Counter()
            lengths = []
            for row in rows:
                tokens = _terms(row[3])
                lengths.append(len(tokens))
                frequencies.update(terms.intersection(tokens))
            average = sum(lengths) / len(rows)
            lexical = []
            if average:
                distribution = json.dumps(frequencies, sort_keys=True)
                candidates = [(_bm25_score(row[3], len(rows), average, distribution), row[0]) for row in rows]
                lexical = [point for score, point in sorted(candidates, key=lambda item: -item[0]) if score > 0]
            scores = Counter()
            for ranking in (lexical, semantic):
                for rank, point in enumerate(dict.fromkeys(ranking), 1):
                    if point in ids:
                        scores[point] += 1 / (60 + rank)
            selected = sorted(scores, key=lambda point: (-scores[point], ids[point][1], ids[point][2]))[:limit]
            results = []
            for point in selected:
                _, path, line, body, revision, stamp = ids[point]
                verified = stamp.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                results.append(_citation(path, line, body, revision, verified))
            return results


def _read_private_json(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.getuid() or info.st_nlink != 1:
                raise RetrievalDenied("private database configuration required")
            raw = handle.read(4097)
        if len(raw) > 4096:
            raise RetrievalDenied("invalid database configuration")
        return _local_config(json.loads(raw, object_pairs_hook=_unique_object))
    except (OSError, ValueError, RecursionError):
        raise RetrievalDenied("private database configuration unavailable") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg-config", required=True, type=Path)
    actions = parser.add_subparsers(dest="action", required=True)
    setup = actions.add_parser("migrate")
    setup.add_argument("--runtime-role", required=True)
    for name in ("ingest", "search", "forget"):
        action = actions.add_parser(name)
        action.add_argument("--owner-id", required=True)
        action.add_argument("--clearance", required=True, choices=LEVELS)
        action.add_argument("--qdrant-port", required=True, type=int)
        action.add_argument("--model-directory", required=True, type=Path)
        if name == "ingest":
            action.add_argument("--root", required=True, type=Path)
            action.add_argument("--path", required=True)
            action.add_argument("--sha256", required=True)
            action.add_argument("--access-level", required=True, choices=LEVELS)
            action.add_argument("--retention-days", type=int, default=30)
        elif name == "search":
            action.add_argument("query")
            action.add_argument("--limit", type=int, default=10)
        else:
            action.add_argument("path")
    args = parser.parse_args()
    try:
        config = _read_private_json(args.pg_config)
        if args.action == "migrate":
            migrate(config, args.runtime_role)
            report = {"schema": SCHEMA, "created": True}
        else:
            _identity(args.owner_id, args.clearance)
            app = HybridRetrieval(config, QdrantVectors(args.qdrant_port), E5Embedding(args.model_directory))
            scope = {"owner_id": args.owner_id, "clearance": args.clearance}
            if args.action == "ingest":
                data = _read_approved_file(args.root, args.path, args.sha256)
                report = app.ingest(args.path, data, access_level=args.access_level, retention_days=args.retention_days, **scope)
            elif args.action == "search":
                report = {"results": app.search(args.query, limit=args.limit, **scope)}
            else:
                report = app.forget(args.path, **scope)
    except RetrievalDenied as error:
        parser.exit(2, f"{error}\n")
    except (ImportError, OSError):
        parser.exit(2, "local hybrid dependencies unavailable\n")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
