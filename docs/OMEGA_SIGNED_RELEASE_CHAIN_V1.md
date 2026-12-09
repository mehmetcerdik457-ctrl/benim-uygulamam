# OMEGA-100 signed release-chain evidence (candidate only)

The offline verifier checks evidence only. It never deploys, rolls back, signs for a party, rebuilds an artifact, or grants production acceptance. It always reports `production_accepted=false`.

## Trusted context and challenge registry

The operator supplies trusted context independently of the receipt: source commit, candidate artifact digest, rollback digest, acceptance digest, target, deployment ID, repository/PR scope, challenge purpose, a fresh 32-byte challenge, and its expiry. Digests and challenge are 64 lowercase hexadecimal characters; the commit is 40 lowercase hexadecimal characters. The purpose is exactly `AUDIT` or `REPRODUCE`. The purpose is signed and stored with the challenge, so a challenge issued for an audit cannot be replayed as a reproduction authorization. This verifier performs neither operation; it only checks the purpose-bound evidence.

A trusted challenge issuer provisions a SQLite database before verification. The table must be named `deployment_challenges_v1` and contain exactly these columns: `challenge` (primary key), `scope`, `purpose`, `source_commit`, `artifact_sha256`, `rollback_sha256`, `acceptance_sha256`, `target`, `deployment_id`, `issued_at`, `expires_at`, `state`, `consumed_at`, and `receipt_sha256`. The issuer inserts a unique row with `state='ISSUED'`; there is no verifier-side challenge creation or row deletion. The CLI requires an absolute registry path to a regular file owned by the current user with mode `0600`. Its parent directories cannot be writable by group/other users, except a root-owned sticky directory such as `/tmp`.

On a valid receipt and bundle, the verifier consumes the challenge in a SQLite `BEGIN IMMEDIATE` transaction with `synchronous=FULL`. Only one concurrent verifier can consume it. The consumed row is retained. Expired, revoked, mismatched, unknown, or already consumed challenges fail closed. A bundle digest mismatch does not consume the challenge, allowing the operator to correct a local file before expiry; it does not authorize a different signed digest.

This protects concurrent use of the same database file. Deleting, restoring, replacing, or rolling back that file can erase replay state. The registry's storage and challenge-issuing service therefore remain trust boundaries. A production deployment would need a separately protected durable monotonic or remote registry and independent operational controls. This candidate does not assert that such production services or keys are provisioned.

## Receipt and signatures

The envelope contains exactly `payload`, `auditor_signature`, `owner_signature`, and `execution_signature`. The payload schema is `omega.deployment-attestation.v2`; it contains the trusted context and ordered stages `build`, `deploy`, `smoke`, and `rollback`. Each stage contains `stage`, `result` (`PASS`), `log_path`, and `log_sha256`.

Auditor and owner independently sign the canonical UTF-8 JSON payload (`sort_keys=True`, `separators=(',', ':')`, `ensure_ascii=True`) with distinct Ed25519 keys. The execution authority signs a separate canonical object with schema `omega.release-execution-attestation.v1` and the complete payload. All three public keys are independently supplied and must be distinct. Private keys remain in separate trusted environments. The verifier does not establish that a log assertion is true or that its signer is an actual CI provider.

Four separate nonempty regular logs are required, each at most 25 MiB. Symlinks, hard links, traversal and duplicate paths are denied on Linux. All input paths, expected context, registry and public key files must be operator-controlled. Never take trusted context or keys from the receipt.

## Verify

```bash
python -m pytest -q tests/test_omega_attested_release_chain_v1.py
python -m scripts.omega_attested_release_chain_v1 \
  --receipt /secure/receipt.json --expected /secure/expected.json \
  --root /secure/evidence --auditor-key /secure/auditor.pem \
  --owner-key /secure/owner.pem --execution-key /secure/execution.pem \
  --challenge-registry /secure/deployment-challenges.sqlite
```

Exit 0 means the three signatures, trusted-context equality, stage completeness, local log hashes and one-time challenge consumption passed. Exit 1 denies. Both outcomes return `production_accepted=false`. Re-audit and reproduction require separately issued purpose-bound challenges. This verifier does not rebuild, deploy, or authorize an external executor.

## Verify local release files

Add `--bundle-paths /secure/bundle-paths.json` to the command above to check the three local files against the digests in the independently trusted context and signed receipt. The operator supplies paths relative to `--root`:

```json
{
  "artifact": "releases/candidate.zip",
  "rollback": "releases/previous.zip",
  "acceptance": "evidence/acceptance.json"
}
```

The verifier requires three distinct regular files separate from the stage logs and streams their SHA-256 hashes. In this mode, exit 0 requires `bundle_files_verified` and `attestation_verified` to be true. A successful check consumes the challenge once; later verification needs a fresh challenge. `production_accepted` remains false. A result confirms local bytes and signatures only. Actual deployment and rollback require evidence from the target environment.

Rollback of this candidate: close the draft PR or separately review a revert on the integration branch. Do not change main, account associations, credentials, billing or production.
