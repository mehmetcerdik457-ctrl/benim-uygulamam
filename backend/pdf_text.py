"""Extract text from approved PDFs using an isolated system Poppler worker."""
import subprocess
from pathlib import Path
from tempfile import TemporaryFile

MAX_PDF_BYTES = 128 * 1024
MAX_PDF_PAGES = 32
MAX_OUTPUT_BYTES = 128 * 1024
SANDBOX = (
    "/usr/bin/prlimit",
    "--as=402653184:402653184", "--cpu=3:3", f"--fsize={MAX_OUTPUT_BYTES + 1}:{MAX_OUTPUT_BYTES + 1}",
    "--nofile=64:64", "--core=0:0", "--",
    "/usr/bin/bwrap", "--unshare-all", "--unshare-user", "--unshare-net", "--disable-userns",
    "--cap-drop", "ALL", "--die-with-parent", "--new-session",
    "--ro-bind", "/usr", "/usr",
    "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
    "--ro-bind-try", "/etc/fonts", "/etc/fonts",
    "--dev", "/dev", "--tmpfs", "/tmp", "--clearenv",
    "--setenv", "LC_ALL", "C.UTF-8", "--setenv", "XDG_CACHE_HOME", "/tmp", "--",
)
PDFTOTEXT = "/usr/bin/pdftotext"


class PdfDenied(ValueError):
    """A PDF extraction failure without parser or document contents."""


def extract_pages(data):
    """Read PDF bytes through stdin and return page-separated Unicode text."""
    if not isinstance(data, bytes) or len(data) > MAX_PDF_BYTES or not data.startswith(b"%PDF-"):
        raise PdfDenied("invalid or oversized PDF document")
    if not all(Path(tool).is_file() for tool in (SANDBOX[0], "/usr/bin/bwrap", PDFTOTEXT)):
        raise PdfDenied("isolated PDF extractor unavailable")
    command = (
        *SANDBOX, PDFTOTEXT, "-enc", "UTF-8", "-eol", "unix",
        "-l", str(MAX_PDF_PAGES + 1), "-", "-",
    )
    try:
        with TemporaryFile() as output, TemporaryFile() as diagnostics:
            subprocess.run(command, input=data, stdout=output, stderr=diagnostics,
                           env={}, timeout=8, check=True)
            diagnostics.seek(0)
            if diagnostics.read(1):
                raise PdfDenied("isolated PDF extractor reported a diagnostic")
            output.seek(0)
            payload = output.read(MAX_OUTPUT_BYTES + 1)
    except (OSError, subprocess.SubprocessError):
        raise PdfDenied("isolated PDF extraction failed") from None
    if len(payload) > MAX_OUTPUT_BYTES or not payload.endswith(b"\f"):
        raise PdfDenied("PDF output limit or page delimiter invalid")
    try:
        pages = payload[:-1].decode("utf-8").split("\f")
    except UnicodeError:
        raise PdfDenied("invalid PDF text encoding") from None
    if len(pages) > MAX_PDF_PAGES or not any(page.strip() for page in pages):
        raise PdfDenied("PDF page limit exceeded or text unavailable")
    return pages
