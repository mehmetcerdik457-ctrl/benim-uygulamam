import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from backend.retrieval import LocalRetrieval, RetrievalDenied
from backend.pdf_text import MAX_OUTPUT_BYTES, PDFTOTEXT, SANDBOX, PdfDenied, extract_pages


OWNER = "a" * 64


def pdf_with_pages(*pages):
    """Render a minimal valid text PDF without a fixture dependency."""
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Count {len(pages)} /Kids [{' '.join(f'{4 + 2 * n} 0 R' for n in range(len(pages)))}] >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for n, lines in enumerate(pages):
        objects.append(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * n} 0 R >>"
        )
        content = "BT /F1 12 Tf 30 750 Td 14 TL "
        content += " T* ".join(f"({line}) Tj" for line in lines) + " ET\n"
        objects.append(f"<< /Length {len(content)} >>\nstream\n{content}endstream")
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{index} 0 obj\n{obj}\nendobj\n".encode("ascii"))
    xref = len(data)
    data.extend(f"xref\n0 {len(offsets) + 1}\n0000000000 65535 f \n".encode("ascii"))
    data.extend("".join(f"{offset:010} 00000 n \n" for offset in offsets).encode("ascii"))
    data.extend(f"trailer\n<< /Size {len(offsets) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii"))
    return bytes(data)


def sandbox_unavailable(reason):
    if os.environ.get("OMEGA_REQUIRE_PDF_SANDBOX") == "1":
        pytest.fail(reason)
    pytest.skip(reason)


@pytest.fixture(scope="module")
def sandbox_available():
    if not all(Path(tool).is_file() for tool in (SANDBOX[0], "/usr/bin/bwrap", PDFTOTEXT)):
        sandbox_unavailable("optional PDF extractor packages are unavailable")
    probe = subprocess.run([*SANDBOX, "/usr/bin/true"], timeout=8, capture_output=True)
    if probe.returncode:
        sandbox_unavailable("optional PDF extractor namespaces are unavailable")


def test_pdf_sandbox_has_no_workspace_mount_or_external_interface(sandbox_available):
    probe = subprocess.run([*SANDBOX, "/usr/bin/python3", "-c", """
import os, socket
assert not os.path.exists('/workspace')
assert [name for _, name in socket.if_nameindex()] == ['lo']
"""], timeout=8, check=True, capture_output=True)
    assert probe.stderr == b""


def test_pdf_is_explicit_and_returns_page_row_and_original_revision(sandbox_available):
    data = pdf_with_pages(["Check installation"], ["first row", "offline evidence"])
    with sqlite3.connect(":memory:") as db:
        index = LocalRetrieval(db, clock=lambda: datetime(2026, 12, 3, 12, tzinfo=timezone.utc))
        with pytest.raises(RetrievalDenied):
            index.ingest("approved.pdf", data, owner_id=OWNER, access_level="internal")
        index.ingest("approved.pdf", data, owner_id=OWNER, access_level="internal", document_format="pdf")
        assert index.search("offline", owner_id=OWNER, clearance="public") == []
        assert index.search("offline evidence", owner_id=OWNER, clearance="internal") == [{
            "path": "approved.pdf", "line": 3, "text": "offline evidence",
            "revision": hashlib.sha256(data).hexdigest(), "verified_at": "2026-12-03T12:00:00Z",
            "untrusted_content": True, "pdf": {"page": 2, "row": 2},
        }]
        assert index.forget("approved.pdf", owner_id=OWNER, clearance="internal")
        assert index.search("offline", owner_id=OWNER, clearance="internal") == []


@pytest.mark.parametrize("data", [
    b"%PDF-1.4\nbroken bytes\n",
    pdf_with_pages(*(["too many pages"],) * 33),
    pdf_with_pages(["password = fixture"]),
    pdf_with_pages([]),
])
def test_pdf_abort_leaves_existing_revision_intact(sandbox_available, data):
    previous = pdf_with_pages(["verified text"])
    with sqlite3.connect(":memory:") as db:
        index = LocalRetrieval(db)
        labels = {"owner_id": OWNER, "access_level": "public", "document_format": "pdf"}
        revision = index.ingest("approved.pdf", previous, **labels)
        with pytest.raises(RetrievalDenied):
            index.ingest("approved.pdf", data, **labels)
        rows = index.search("verified", owner_id=OWNER, clearance="public")
        assert len(rows) == 1 and rows[0]["revision"] == revision
        assert db.execute("SELECT COUNT(*) FROM knowledge_documents").fetchone() == (1,)


def test_pdf_cli_verifies_hash_before_parsing(sandbox_available, tmp_path):
    source = tmp_path / "source.pdf"
    data = pdf_with_pages(["operator guide"])
    source.write_bytes(data)
    args = [sys.executable, "-m", "backend.retrieval", "--db", str(tmp_path / "pdf.sqlite"),
            "--owner-id", OWNER, "--clearance", "public"]
    ingest = [*args, "ingest", "--root", str(tmp_path), "--path", source.name,
              "--access-level", "public", "--format", "pdf"]
    denied = subprocess.run([*ingest, "--sha256", OWNER], capture_output=True, text=True)
    assert denied.returncode == 2 and "checksum mismatch" in denied.stderr
    checksum = hashlib.sha256(data).hexdigest()
    subprocess.run([*ingest, "--sha256", checksum], check=True, capture_output=True)
    query = subprocess.run([*args, "search", "operator"], check=True, capture_output=True, text=True)
    assert json.loads(query.stdout)["results"][0]["pdf"] == {"page": 1, "row": 1}


@pytest.mark.parametrize("failure", ["timeout", "oversized"])
def test_pdf_worker_keeps_failures_bounded(monkeypatch, failure):
    monkeypatch.setattr(Path, "is_file", lambda path: True)

    def fake_worker(command, *, stdout, timeout, **kwargs):
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, timeout)
        stdout.write(b"x" * (MAX_OUTPUT_BYTES + 1))

    monkeypatch.setattr(subprocess, "run", fake_worker)
    with pytest.raises(PdfDenied):
        extract_pages(pdf_with_pages(["bounded PDF"]))
