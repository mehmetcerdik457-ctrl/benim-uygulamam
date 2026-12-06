"""Resolve the checked, source-only V34 runtime shared by local entry points."""

import hashlib
import json
from pathlib import Path

SOURCE_CATALOG_SHA256 = "0235e9b1fce5874fd127e398d6f917179c639b5ddb245f2249b9df6913b7c608"
PATCHED_QUEUE_SHA256 = "125c69fbdce826631f76aba5f1a76cdfcd07915b5cd9dc1bccf6d1b544fb2779"



def verified_runtime(root):
    for runtime in (root / "omega_runtime/v34_candidate", root / "v34_runtime_candidate"):
        if runtime.exists():
            break
    else:
        raise ValueError("V34 kaynak dışa aktarımı bulunamadı. Doğrulanmış teslim paketini kullanın.")

    manifest_path = runtime / "runtime_manifest.json"
    if runtime.is_symlink() or manifest_path.is_symlink():
        raise ValueError("V34 kaynak yolu sembolik bağlantı olamaz")
    catalog = (root / "evidence/omega_v34_source_manifest.json").read_bytes()
    if hashlib.sha256(catalog).hexdigest() != SOURCE_CATALOG_SHA256:
        raise ValueError("V34 kaynak kataloğu eşleşmiyor")
    expected = {item["path"]: item["sha256"] for item in json.loads(catalog)["source_manifest"]
                if Path(item["path"]).name == item["path"]}
    expected["omega_postgres.py"] = PATCHED_QUEUE_SHA256
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schema") != "omega.runtime-candidate.v1":
        raise ValueError("V34 kaynak manifesti geçersiz")
    verified = set()
    for item in manifest["files"]:
        name = item["path"]
        source = runtime / name
        if (expected.get(name) != item["sha256"] or name in verified or source.is_symlink()
                or not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != item["sha256"]):
            raise ValueError("V34 kaynak bütünlüğü doğrulanamadı")
        verified.add(name)

    if verified != set(expected) or {entry.name for entry in runtime.iterdir()} != verified | {manifest_path.name}:
        raise ValueError("V34 Python kaynak listesi doğrulanamadı")
    return runtime
