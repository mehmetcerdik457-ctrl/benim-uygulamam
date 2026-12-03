# OMEGA-029 / OMEGA-093 cross-cluster restore evidence

This workflow exercises two separate disposable PostgreSQL 16 service containers on a GitHub-hosted runner. It does not connect to owner, staging or production databases. Source and target names, loopback ports, cluster identity and empty schema checks are mandatory.

The script migrates the source, uses synthetic active/deleted records and a used nonce, dumps schema4 with pg_dump, hashes the archive, and intentionally attempts a restore without the required roles. That restore must fail and leave the target empty. It then provisions only fixture roles, restores in a single transaction, compares the exact three-table snapshot, reruns the SQL ACL/tombstone tests and tests replay denial through the restored nonadmin login. The original data must remain unchanged after the test.

The workflow log contains the backup SHA-256, checked-out source commit and distinct PASS markers. The archive contains synthetic data only and is deleted at job end. This is implementation evidence, not independent acceptance or a production backup. It does not prove host loss recovery, real staging restore, encryption/key recovery, downgrade migration, retention, RTO/RPO, or physical device acceptance. No production access is required or authorized.

Verification command, only within the designated fresh CI environment:
```bash
bash -n omega_core/ci_cross_cluster_restore.sh
bash omega_core/ci_cross_cluster_restore.sh
```

Rollback: close the draft without merging; the CI fixture containers are ephemeral. Do not execute this script against existing databases.
