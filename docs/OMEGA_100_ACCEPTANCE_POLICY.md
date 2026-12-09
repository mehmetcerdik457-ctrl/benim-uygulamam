# PROJECT OMEGA: independent 100-requirement acceptance gate

Status: **NOT PRODUCTION ACCEPTED.** This is an acceptance-control contribution, not the implementation of the original 100 requirements.

The `evidence/omega-100-acceptance.json` manifest has exactly `OMEGA-001` through `OMEGA-100`. All entries are explicitly `BLOCKED` with reasons until evidence is reviewed. The authoritative requirements remain in the owner's master specification; this public repository does not receive private evidence, secret values, model weights, or user data.

The offline CLI validates the full ID set and per-record state. `BLOCKED` is an explicit negative verdict, not a fabricated success. `VERIFIED` entries require independently pinned scope and source commit/tree, a bounded local test log matching its SHA-256, the exact requirement identity, a run ID, a device/platform, owner acceptance, and three independent Ed25519 signatures: auditor, owner, and execution authority. The execution signature binds scope, requirement ID, source commit/tree, requirement fingerprint, test-log digest, run ID, and device. Supply the three public keys from independent trusted sources with `--trusted-pubkey`, `--owner-pubkey`, and `--execution-pubkey`; the CLI also requires `--expected-scope`, `--expected-source-commit`, and `--expected-source-tree`. No public or private keys are shipped in the repository. **SHA-256 alone is integrity, not signer identity.** A signature proves who signed the metadata, not that the signer observed a genuine run; the execution key must belong to the trusted CI/device attestation service. Challenge expiry and replay prevention still require an external durable challenge registry. Never sign metadata merely to obtain PASS.

```
PYTHONPATH=. python -m unittest discover -s tests -p 'test_omega_acceptance_gate.py' -v
python scripts/omega_acceptance_gate.py --manifest evidence/omega-100-acceptance.json
python scripts/omega_acceptance_gate.py --manifest evidence/omega-100-acceptance.json --enforce
```

The first two commands should succeed on a valid blocked baseline. `--enforce` **must fail** until all 100 independently verified. Logs may disclose sensitive content; only sanitized, explicitly authorized evidence should be copied into a future controlled evidence root.

The status report is a separate control, not an auto-deploy trigger. A complete signed release additionally requires the exact integrated commit, security/owner review, tests on approved platforms, reproducible artifact digest, rollback rehearsal and live deployment receipt. No branch merge, production release, or privilege broadening is authorized by this gate.

## Independent findings addressed (11 Nov 2026)

The inventory job may succeed while 100/100 production acceptance is denied. It is
**not** a deployment check. A separate `workflow_dispatch` job,
`release-admission-deny-only`, runs the CLI with `--enforce` as a hard-failing
command. The job has no secrets, no provider access and no deployment actions;
given the public blocked manifest, its failure is the expected result.
It cannot issue release approval. A trusted, private acceptance runner would
have to supply the exact approved artifact, signed logs, independent auditor
and owner public keys and authenticated test-device receipts before deciding
whether to approve any actual deployment.

The JSON parser now rejects duplicate property names (including nested
objects), NaN and infinity. The evidence receipt rejects unsigned extra fields.
These are control hardening measures, not proof that the system is production-ready.

## Safety correction — requirement proofs are not deployment proofs

The offline gate now reports two deliberately different signals:

- `requirements_verified` is true only if every one of OMEGA-001..100
  contains verifiable signed requirement evidence. Use
  `--enforce-requirements` in an authorized private verification environment
  to enforce this standard alone. It does **not** authorize deployment.
- `production_accepted` remains **false** and `--enforce` denies the release.
  This public repository does not yet implement a trusted independent
  deployment/build/smoke/rollback attestation verifier. Even 100 correctly
  signed test receipts cannot substitute for a deployed, monitored service.

The new positive cryptographic regression deliberately signs all 100
requirement test receipts with **ephemeral test keys** and verifies that
`--enforce-requirements` succeeds while `--enforce` still refuses production.
These are synthetic fixtures, not owner credentials or actual product tests.
The Ed25519 positive unit tests are now required, never skipped for a missing
cryptography package; fail closed if it is unavailable.

## 100-text SHA-256 source binding (11 Nov 2026)

The original Google Doc and private Google Sheet were independently compared: 100/100 numbered phase+description entries match exactly; mismatches: zero. Public `evidence/omega-100-spec-fingerprints.json` contains only SHA-256 digests and phases, not requirement texts or private evidence. Canonical digest pin: `d5a3a415efbfbf12eefd862f30d59ca33755add2f1a2859c76fc03b3c49824fc`.

Each signed proof now includes `requirement_sha256` in the cryptographic message, and the verifier rejects a signature applied to a different requirement description. The public catalog is checksum pinned by reviewed Python code. A future private-source update requires an independently reviewed new catalog SHA and new signatures; this is not an automatic authorization.

To verify a CSV export locally, without uploading its contents, run:

```sh
python scripts/omega_acceptance_gate.py --master-csv /authorized/local/master.csv
```

The CSV must contain exactly 100 rows and columns `MADDE,FAZ,ÖZGÜN GEREKSİNİM`; comparison requires identical UTF-8 requirement text. Normal GitHub CI does not read a private CSV and reports `master_source_verified=false`. Source integrity is separate from requirement acceptance and production deployment.
