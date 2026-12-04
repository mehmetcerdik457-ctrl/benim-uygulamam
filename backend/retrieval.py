"""Offline lexical retrieval over explicitly selected, non-sensitive documents."""
import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
import stat
import unicodedata
from collections import Counter
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from backend.metadata import MetadataStore
from backend.pdf_text import PdfDenied, extract_pages

MAX_DOCUMENT_BYTES = 128 * 1024
MAX_DOCUMENTS = 500
MAX_LINES = 512
MAX_LINE_CHARS = 1000
MAX_INDEX_TERMS = 8192
MAX_QUERY_CHARS = 256
FORMATS = {".md", ".markdown", ".json", ".txt"}
CHAT_SUFFIX = ".jsonl"
PDF_SUFFIX = ".pdf"
STRUCTURED_SUFFIXES = (CHAT_SUFFIX, PDF_SUFFIX)
CHAT_SCHEMA = "omega.chat-export.v1"
CHAT_ROLES = {"user", "assistant", "system"}
UTC_TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
LEVELS = ("public", "internal")
DIGEST = re.compile(r"[0-9a-f]{64}")
TERMS = re.compile(r"[^\W_]+", re.UNICODE)
SECRET = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"
    r"|\b(?:github_pat_|gh[pousr]_|sk-(?:proj-)?|xox[baprs]-)[A-Za-z0-9_-]{8,}"
    r"|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"
    r"|\b(?:password|passwd|client[_ -]?secret|api[_ -]?key|access[_ -]?token|refresh[_ -]?token|authorization)"
    r"""["']?\s*[:=]\s*\S"""
    r"|\bBearer\s+[A-Za-z0-9_.~+/=-]{8,}",
    re.IGNORECASE,
)


class RetrievalDenied(ValueError):
    """A bounded error safe to display without source contents."""


def _source_path(path):
    if not isinstance(path, str) or len(path) > 240:
        raise RetrievalDenied("invalid document path")
    candidate = PurePosixPath(path)
    if (
        str(candidate) != path
        or candidate.is_absolute()
        or not candidate.parts
        or any(part.startswith(".") for part in candidate.parts)
        or any(char in path for char in ("\\", ":", "\x00", "\n", "\r"))
        or candidate.suffix.lower() not in FORMATS | set(STRUCTURED_SUFFIXES)
    ):
        raise RetrievalDenied("invalid document path")
    return candidate


def _identity(owner_id, clearance):
    if not isinstance(owner_id, str) or not DIGEST.fullmatch(owner_id) or clearance not in LEVELS:
        raise RetrievalDenied("invalid local owner scope")


def _terms(text):
    folded = unicodedata.normalize("NFKC", text).lower()
    # U+0130 lowercases to i plus a combining dot in Unicode.
    return TERMS.findall(folded.replace("i\u0307", "i").casefold())


def _term_count(text):
    return len(_terms(text))


def _line_text(path, body):
    return json.loads(body)["text"] if path.lower().endswith(STRUCTURED_SUFFIXES) else body


def _bm25_score(text, corpus_size, average_length, document_frequencies):
    frequencies = Counter(_terms(text))
    k1, b = 1.2, 0.75
    length_penalty = k1 * (1 - b + b * frequencies.total() / average_length)
    return math.fsum(
        math.log1p((corpus_size - documents + 0.5) / (documents + 0.5))
        * (count * (k1 + 1)) / (count + length_penalty)
        for term, documents in sorted(json.loads(document_frequencies).items())
        if (count := frequencies[term])
    )


def read_authorized_document(root, path, sha256):
    source = _source_path(path)
    if not isinstance(sha256, str) or not DIGEST.fullmatch(sha256):
        raise RetrievalDenied("invalid approved document checksum")
    try:
        base = Path(root).resolve(strict=True)
        file = base.joinpath(*source.parts)
        if file != file.resolve(strict=True):
            raise RetrievalDenied("document symlinks are forbidden")
        fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= MAX_DOCUMENT_BYTES:
                raise RetrievalDenied("invalid document size or type")
            data = handle.read(MAX_DOCUMENT_BYTES + 1)
    except OSError:
        raise RetrievalDenied("approved document unavailable") from None
    if len(data) > MAX_DOCUMENT_BYTES or hashlib.sha256(data).hexdigest() != sha256:
        raise RetrievalDenied("approved document checksum mismatch")
    return data


def _document_text(data):
    if not isinstance(data, bytes) or not 1 <= len(data) <= MAX_DOCUMENT_BYTES:
        raise RetrievalDenied("invalid document size or type")
    try:
        return data.decode("utf-8-sig")
    except UnicodeError:
        raise RetrievalDenied("invalid UTF-8 document") from None


def _check_indexable_text(text):
    if any(
        unicodedata.category(char) in ("Cc", "Cf", "Cs") and char not in "\t\r\n"
        for char in text
    ) or SECRET.search(text):
        raise RetrievalDenied("sensitive or unsupported document")


def _text_lines(path, text):
    _check_indexable_text(text)
    if path.suffix.lower() == ".json":
        try:
            # Check decoded JSON too, including escaped property names and values.
            checked_text = json.dumps(json.loads(text), ensure_ascii=False)
        except (ValueError, RecursionError):
            raise RetrievalDenied("invalid JSON document") from None
        if SECRET.search(checked_text):
            raise RetrievalDenied("sensitive or unsupported document")
    lines = text.splitlines()
    if not 1 <= len(lines) <= MAX_LINES or any(len(line) > MAX_LINE_CHARS for line in lines):
        raise RetrievalDenied("document line limit exceeded")
    return [(number, line, line) for number, line in enumerate(lines, 1)]


def _unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate JSON member")
        result[key] = value
    return result


def _chat_message(line):
    try:
        message = json.loads(line, object_pairs_hook=_unique_object)
        if not isinstance(message, dict) or set(message) != {"role", "timestamp", "text"}:
            raise ValueError("unsupported message fields")
        role, timestamp, content = (message[name] for name in ("role", "timestamp", "text"))
        if (
            not isinstance(role, str) or role not in CHAT_ROLES
            or not isinstance(timestamp, str) or not UTC_TIMESTAMP.fullmatch(timestamp)
            or not isinstance(content, str) or not content.strip() or len(content) > MAX_LINE_CHARS
        ):
            raise ValueError("invalid message values")
        datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, RecursionError):
        raise RetrievalDenied("invalid chat message") from None
    _check_indexable_text(content)
    return message


def _chat_lines(text):
    _check_indexable_text(text)
    lines = text.removesuffix("\n").split("\n")
    if not 2 <= len(lines) <= MAX_LINES or any(len(line) > MAX_LINE_CHARS for line in lines):
        raise RetrievalDenied("chat export line limit exceeded")
    try:
        header = json.loads(lines[0], object_pairs_hook=_unique_object)
    except (ValueError, RecursionError):
        raise RetrievalDenied("invalid chat export header") from None
    if header != {"schema": CHAT_SCHEMA}:
        raise RetrievalDenied("unknown chat export schema")
    rows = []
    for number, line in enumerate(lines[1:], 2):
        message = _chat_message(line)
        body = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
        rows.append((number, body, message["text"]))
    return rows


def _pdf_lines(data):
    try:
        pages = extract_pages(data)
    except PdfDenied as error:
        raise RetrievalDenied(str(error)) from None
    rows = []
    lines_examined = 0
    for page_number, page in enumerate(pages, 1):
        _check_indexable_text(page)
        lines = page.splitlines()
        lines_examined += len(lines)
        if lines_examined > MAX_LINES or any(len(line) > MAX_LINE_CHARS for line in lines):
            raise RetrievalDenied("PDF line limit exceeded")
        for row_number, text in enumerate(lines, 1):
            if text.strip():
                body = json.dumps(dict(page=page_number, row=row_number, text=text), ensure_ascii=False)
                rows.append((len(rows) + 1, body, text))
    return rows


def _document_lines(path, data, document_format):
    source = _source_path(path)
    suffix = source.suffix.lower()
    if document_format == "chat-jsonl" and suffix == CHAT_SUFFIX:
        return _chat_lines(_document_text(data))
    if document_format == "pdf" and suffix == PDF_SUFFIX:
        return _pdf_lines(data)
    if document_format == "document" and suffix in FORMATS:
        return _text_lines(source, _document_text(data))
    raise RetrievalDenied("choose the approved format matching the source extension")


def _citation(path, line, body, checksum, verified):
    result = dict(path=path, line=line, text=body, revision=checksum,
                  verified_at=verified, untrusted_content=True)
    if path.lower().endswith(CHAT_SUFFIX):
        message = json.loads(body)
        result["text"] = message["text"]
        result["chat"] = {name: message[name] for name in ("role", "timestamp")}
    elif path.lower().endswith(PDF_SUFFIX):
        extracted = json.loads(body)
        result["text"] = extracted["text"]
        result["pdf"] = {name: extracted[name] for name in ("page", "row")}
    return result


ELIGIBLE_SOURCES = """
    SELECT d.source_id, d.path, c.checksum, p.verified_at
    FROM knowledge_documents d
    JOIN provenance p ON p.source_id=d.source_id
    JOIN provenance_checksums c ON c.source_id=d.source_id
    WHERE d.owner_id=? AND p.owner_id=?
      AND (p.access_level='public' OR (?='internal' AND p.access_level='internal'))
      AND p.verified_at<=? AND unixepoch(?)<unixepoch(p.verified_at)+p.retention_days*86400
"""


class LocalRetrieval:
    """Accept only trusted local caller scopes. No network or model calls."""

    def __init__(self, db, *, clock=None, read_only=False):
        self.db = db
        self._clock = clock if clock is not None else lambda: datetime.now(timezone.utc)
        self._read_only = read_only
        db.create_function("omega_term_count", 1, _term_count, deterministic=True)
        db.create_function("omega_line_text", 2, _line_text, deterministic=True)
        db.create_function("omega_bm25_score", 4, _bm25_score, deterministic=True)
        if read_only:
            return
        self._metadata = MetadataStore(db, clock=self._clock)
        db.execute("PRAGMA secure_delete=ON")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS knowledge_documents (
                source_id TEXT PRIMARY KEY REFERENCES provenance(source_id),
                owner_id TEXT NOT NULL,
                path TEXT NOT NULL,
                UNIQUE (owner_id, path)
            );
            CREATE TABLE IF NOT EXISTS knowledge_lines (
                source_id TEXT NOT NULL REFERENCES knowledge_documents(source_id) ON DELETE CASCADE,
                line INTEGER NOT NULL,
                body TEXT NOT NULL,
                PRIMARY KEY (source_id, line)
            );
            CREATE TABLE IF NOT EXISTS knowledge_tokens (
                source_id TEXT NOT NULL,
                line INTEGER NOT NULL,
                term TEXT NOT NULL,
                PRIMARY KEY (term, source_id, line),
                FOREIGN KEY (source_id, line) REFERENCES knowledge_lines(source_id, line) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS knowledge_tokens_by_line ON knowledge_tokens(source_id, line);
        """)

    def _now(self):
        now = self._clock()
        if not isinstance(now, datetime) or now.utcoffset() is None:
            raise RetrievalDenied("invalid verification clock")
        return now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    @contextmanager
    def _write(self):
        if self._read_only:
            raise RetrievalDenied("document index is read-only")
        self.db.execute("SAVEPOINT omega_retrieval_write")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK TO omega_retrieval_write")
            raise
        finally:
            self.db.execute("RELEASE omega_retrieval_write")

    def _discard(self, source_id):
        self.db.execute("DELETE FROM knowledge_documents WHERE source_id=?", (source_id,))
        self.db.execute("DELETE FROM provenance_checksums WHERE source_id=?", (source_id,))
        self.db.execute("DELETE FROM provenance WHERE source_id=?", (source_id,))

    def ingest(self, path, data, *, owner_id, access_level, retention_days=30, document_format="document"):
        _identity(owner_id, access_level)
        lines = _document_lines(path, data, document_format)
        tokens = [(number, term) for number, _, text in lines for term in set(_terms(text))]
        if len(tokens) > MAX_INDEX_TERMS:
            raise RetrievalDenied("document term limit exceeded")
        if type(retention_days) is not int or not 1 <= retention_days <= 365:
            raise RetrievalDenied("invalid document retention")
        revision = hashlib.sha256(data).hexdigest()
        source_id = hashlib.sha256(f"omega-knowledge-v1\0{owner_id}\0{path}\0{revision}".encode()).hexdigest()
        with self._write():
            # Acquire the write lock before eligibility and resource checks.
            self.db.execute("UPDATE knowledge_documents SET path=path WHERE 0")
            previous = self.db.execute("""
                SELECT d.source_id, p.access_level FROM knowledge_documents d
                JOIN provenance p ON p.source_id=d.source_id WHERE d.owner_id=? AND d.path=?
            """, (owner_id, path)).fetchone()
            if previous is not None and previous[1] != access_level:
                raise RetrievalDenied("document access classification is immutable")
            if previous is None and self.db.execute("SELECT COUNT(*) FROM knowledge_documents").fetchone()[0] >= MAX_DOCUMENTS:
                raise RetrievalDenied("document inventory limit exceeded")
            try:
                self._metadata.record_source(
                    source_id, "local", owner_id, access_level, self._now(), retention_days, checksum=revision
                )
            except ValueError:
                raise RetrievalDenied("document provenance rejected") from None
            if previous is not None and previous[0] == source_id:
                return revision
            if previous is not None:
                self._discard(previous[0])
            self.db.execute("INSERT INTO knowledge_documents VALUES (?, ?, ?)", (source_id, owner_id, path))
            self.db.executemany(
                "INSERT INTO knowledge_lines VALUES (?, ?, ?)",
                ((source_id, number, body) for number, body, _ in lines),
            )
            self.db.executemany(
                "INSERT INTO knowledge_tokens VALUES (?, ?, ?)",
                ((source_id, number, term) for number, term in tokens),
            )
        return revision

    def search(self, query, *, owner_id, clearance, limit=10):
        return self._search_at(query, owner_id, clearance, limit, self._now())

    def _search_at(self, query, owner_id, clearance, limit, now, *, approved=None):
        _identity(owner_id, clearance)
        if not isinstance(query, str) or not 1 <= len(query) <= MAX_QUERY_CHARS or type(limit) is not int or not 1 <= limit <= 25:
            raise RetrievalDenied("invalid search parameters")
        terms = sorted(set(_terms(query)))
        if not 1 <= len(terms) <= 8:
            raise RetrievalDenied("search requires one to eight terms")
        placeholders = ",".join("?" for _ in terms)
        scope_cte = ""
        scope_join = ""
        scope_args = ()
        if approved is not None:
            scope_cte = """
                , approved AS MATERIALIZED (
                    SELECT json_extract(value, '$[0]') AS path,
                           json_extract(value, '$[1]') AS line,
                           json_extract(value, '$[2]') AS revision
                    FROM json_each(?)
                )
            """
            scope_join = "JOIN approved a ON a.path=e.path AND a.revision=e.checksum AND a.line="
            scope_args = (json.dumps(approved),)
        # Each line is a retrieval unit. One SQLite snapshot supplies the eligible
        # corpus and its matches. Query terms still must occur on the cited line.
        rows = self.db.execute(f"""
            WITH eligible AS MATERIALIZED ({ELIGIBLE_SOURCES}) {scope_cte}, hits AS MATERIALIZED (
                SELECT t.source_id, t.line, t.term
                FROM eligible e JOIN knowledge_tokens t ON t.source_id=e.source_id
                {scope_join + "t.line" if scope_join else ""}
                WHERE t.term IN ({placeholders})
            ), matches AS (
                SELECT source_id, line FROM hits GROUP BY source_id, line HAVING COUNT(*)=?
            ), term_counts AS (
                SELECT term, COUNT(*) AS frequency FROM hits GROUP BY term
            ), frequencies AS (
                SELECT json_group_object(term, frequency) AS distribution FROM term_counts
            ), lengths AS MATERIALIZED (
                SELECT omega_term_count(omega_line_text(e.path, l.body)) AS token_count
                FROM eligible e JOIN knowledge_lines l ON l.source_id=e.source_id
                {scope_join + "l.line" if scope_join else ""}
            ), corpus AS (
                SELECT COUNT(*) AS size, AVG(token_count) AS average_length
                FROM lengths WHERE token_count>0
            )
            SELECT e.path, l.line, l.body, e.checksum, e.verified_at
            FROM matches m
            JOIN eligible e ON e.source_id=m.source_id
            JOIN knowledge_lines l ON (l.source_id=m.source_id AND l.line=m.line)
            CROSS JOIN corpus c CROSS JOIN frequencies f
            ORDER BY omega_bm25_score(omega_line_text(e.path, l.body), c.size, c.average_length, f.distribution) DESC,
                     e.path COLLATE BINARY, l.line LIMIT ?
        """, (owner_id, owner_id, clearance, now, now, *scope_args, *terms, len(terms), limit))
        return [_citation(*row) for row in rows]

    def forget(self, path, *, owner_id, clearance):
        _source_path(path)
        _identity(owner_id, clearance)
        with self._write():
            self.db.execute("UPDATE knowledge_documents SET path=path WHERE 0")
            previous = self.db.execute("""
                SELECT d.source_id FROM knowledge_documents d
                JOIN provenance p ON p.source_id=d.source_id
                WHERE d.owner_id=? AND p.owner_id=? AND d.path=?
                  AND (p.access_level='public' OR (?='internal' AND p.access_level='internal'))
            """, (owner_id, owner_id, path, clearance)).fetchone()
            if previous is None:
                return False
            self._discard(previous[0])
        return True


def _private_database(path, *, action):
    flags = os.O_NOFOLLOW | os.O_NONBLOCK
    if action == "search":
        flags |= os.O_RDONLY
    else:
        flags |= os.O_RDWR
    if action == "ingest":
        flags |= os.O_CREAT
    # The directory and database belong to the operator running this CLI.
    parent = path.parent.stat()
    if parent.st_uid != os.getuid() or parent.st_mode & 0o077:
        raise RetrievalDenied("database directory must be private to the current user")
    fd = os.open(path, flags, mode=0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise RetrievalDenied("database must be a private regular file")
    finally:
        os.close(fd)
    mode = "ro" if action == "search" else "rw"
    return sqlite3.connect(f"{path.absolute().as_uri()}?mode={mode}", uri=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--owner-id", required=True)
    parser.add_argument("--clearance", choices=LEVELS, required=True)
    actions = parser.add_subparsers(dest="action", required=True)
    ingest = actions.add_parser("ingest")
    ingest.add_argument("--root", type=Path, required=True)
    ingest.add_argument("--path", required=True)
    ingest.add_argument("--sha256", required=True)
    ingest.add_argument("--format", choices=("document", "chat-jsonl", "pdf"), default="document")
    ingest.add_argument("--access-level", choices=LEVELS, required=True)
    ingest.add_argument("--retention-days", type=int, default=30)
    search = actions.add_parser("search")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=10)
    forget = actions.add_parser("forget")
    forget.add_argument("path")
    args = parser.parse_args()
    try:
        _identity(args.owner_id, args.clearance)
        with closing(_private_database(args.db, action=args.action)) as db:
            index = LocalRetrieval(db, read_only=args.action == "search")
            if args.action == "ingest":
                if LEVELS.index(args.access_level) > LEVELS.index(args.clearance):
                    raise RetrievalDenied("document classification exceeds clearance")
                data = read_authorized_document(args.root, args.path, args.sha256)
                report = {"revision": index.ingest(args.path, data, owner_id=args.owner_id,
                                                   access_level=args.access_level, retention_days=args.retention_days,
                                                   document_format=args.format)}
            elif args.action == "search":
                report = {"results": index.search(args.query, owner_id=args.owner_id,
                                                  clearance=args.clearance, limit=args.limit)}
            else:
                report = {"forgotten": index.forget(args.path, owner_id=args.owner_id, clearance=args.clearance)}
    except RetrievalDenied as error:
        parser.exit(2, f"{error}\n")
    except (OSError, sqlite3.Error):
        parser.exit(2, "private document index unavailable\n")
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
