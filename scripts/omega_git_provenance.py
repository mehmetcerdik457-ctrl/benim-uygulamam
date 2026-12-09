"""Local-only, explicitly scoped bridge between Git snapshots and SQLite provenance.

The caller supplies an already-authorized checkout, source paths and owner
scope. This module is not an HTTP endpoint or an authorization grant.
"""
from datetime import datetime, timezone

from scripts.omega_source_index import checksum_snapshot, digest


def record_git_snapshot(store, repo, commit, paths, *, repo_id, owner_id, access_level,
                        retention_days, clock=None, hash_content=False):
    for scope in (repo_id, owner_id):
        if (not isinstance(scope, str) or len(scope) != 64
                or any(c not in "0123456789abcdef" for c in scope)):
            raise ValueError("invalid provenance scope")
    if (not isinstance(paths, (list, tuple)) or any(not isinstance(p, str) for p in paths)
            or type(hash_content) is not bool):
        raise ValueError("invalid snapshot selection")
    snapshot = checksum_snapshot(repo, commit, None, paths, hash_content=hash_content)
    # The caller injects a trusted clock for tests; no client verification timestamp.
    now = clock() if clock is not None else datetime.now(timezone.utc)
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError("invalid verification clock")
    verified_at = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ids = []
    store.db.execute("SAVEPOINT omega_git_snapshot")
    try:
        for row in snapshot["files"]:
            source_id = digest(f"omega-local-git-v1:{owner_id}:{repo_id}:{commit}:{row['path_id']}")
            store.record_source(source_id, "local", owner_id, access_level, verified_at,
                                retention_days, checksum=row["content_sha256"])
            version = (repo_id, commit, row["path_id"], row["metadata_sha256"])
            store.db.execute(
                """INSERT INTO provenance_git_versions
                   (source_id, repo_id, commit_sha, path_sha256, metadata_sha256)
                   VALUES (?, ?, ?, ?, ?) ON CONFLICT(source_id) DO NOTHING""",
                (source_id, *version),
            )
            bound = store.db.execute(
                """SELECT repo_id, commit_sha, path_sha256, metadata_sha256
                   FROM provenance_git_versions WHERE source_id=?""",
                (source_id,),
            ).fetchone()
            if bound is None or tuple(bound) != version:
                raise ValueError("conflicting Git version")
            ids.append(source_id)
    except BaseException:
        store.db.execute("ROLLBACK TO omega_git_snapshot")
        raise
    finally:
        store.db.execute("RELEASE omega_git_snapshot")
    return {"schema": "omega.git-provenance-receipt.v1", "commit": commit,
            "index_sha256": snapshot["index_sha256"], "source_ids": ids,
            "verified_at": verified_at, "production_accepted": False}
