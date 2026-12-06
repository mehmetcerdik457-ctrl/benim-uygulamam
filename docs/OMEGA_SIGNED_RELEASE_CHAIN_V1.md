# OMEGA-100 signed release-chain evidence (candidate only)

The offline verifier does not deploy, roll back, sign on behalf of anyone or grant production acceptance. Existing structural preflight and 100-item acceptance gate remain unchanged.

## Inputs

Operator supplies trusted context independently of the receipt: source_commit (40 lowercase hex), artifact_sha256, rollback_sha256, acceptance_sha256 (each 64 lowercase hex), target, deployment_id and a fresh random 32-byte challenge represented as 64 lowercase hex. Independently calculate artifact and acceptance manifest digests from verified bytes and bind to the actual target/deployment record. Rollback artifact must differ from candidate. Maintain a consumed-challenge record outside this offline tool; it does not enforce expiry or persist replay state.

The receipt envelope contains exactly payload, auditor_signature and owner_signature. Payload contains schema omega.deployment-attestation.v1, the seven expected fields, and ordered stages build, deploy, smoke, rollback. Each stage contains stage, result (PASS), log_path (relative within the isolated evidence root), log_sha256. Four separate nonempty regular logs, each at most 25 MiB, are required; symlinks, hard links and path traversal are denied on Linux. Sign the UTF-8 canonical JSON payload (sort_keys=True, separators=(',', ':'), ensure_ascii=True) independently with owner and auditor Ed25519 keys, then base64 encode each signature. Private keys remain in their separate trusted environments. All input paths, including expected context and public key files, must be operator-controlled regular local files; never take the trust keys or expected context from the receipt.

## Verify

```bash
python -m pytest -q tests/test_omega_attested_release_chain_v1.py
python -m scripts.omega_attested_release_chain_v1 \
  --receipt /secure/receipt.json --expected /secure/expected.json \
  --root /secure/evidence --auditor-key /secure/auditor.pem \
  --owner-key /secure/owner.pem
```

Exit 0 means receipt signatures, trusted-context equality, stage completeness and local log hashes passed. Exit 1 denies. Both outcomes explicitly return production_accepted=false. Receipt signatures do not prove truth of log assertions, deployment provenance, live environment, artifact bytes, all 100 requirements or physical device testing; those must be independently verified. No real keys or real staging receipts are supplied with this candidate.

## Verify local release files

Add `--bundle-paths /secure/bundle-paths.json` to the command above to check
the three local files against the digests in the independently trusted context
and the signed receipt. The operator supplies the paths relative to
`--root`.

```json
{
  "artifact": "releases/candidate.zip",
  "rollback": "releases/previous.zip",
  "acceptance": "evidence/acceptance.json"
}
```

The verifier requires three distinct regular files separate from the stage
logs and streams their SHA-256 hashes. In this mode, exit 0 requires
`bundle_files_verified` and `attestation_verified` to be true.
`production_accepted` remains false. A result confirms the local bytes and
authorized signatures. The actual deployment and rollback require evidence
from the target environment.

Rollback of this candidate: close the draft PR or separately review a revert on the integration branch. Do not change main, account associations, credentials, billing or production.
