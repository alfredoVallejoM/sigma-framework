# Independent review of automatic execution

Internal engineering review completed on 2026-12-14 by `library_validation`,
independently of the implementation authors. No material finding remains in
the reviewed implementation. Test and gate execution was coordinated by the
root agent; this reviewer read sources, fixtures and recorded evidence without
executing tests, ledger operations or scientific acquisition.

The final gate `automatic-integrated-gate-v4` passed all 23 stages, including
730 tests in 186.71 seconds. All 125 bound inputs matched current files and
included the complete 72-entry canonical source manifest. The verified report
SHA-256 is `1e6855bbe6c1565753a7f8f960e13fc0ded22287760114d97e154b4a0fe4e41e`.
The canonical source hash is
`0e8e3e7af7a6799502d07beaf79b7bc8269b1af35ddfd3b1dec3f9566bf54b53`.
The [machine-readable receipt](paper-automatic-internal-review.json) and
[engineering report](paper-evidence/automatic-engineering-gate.json) preserve
the source mapping, evidence hashes, review roles and findings.

The explicit user instruction authorizes automatic scientific execution under
the original aggregate limits: 480 CPU minutes, 240 absolute wall minutes from
the original start, four workers, 2 GiB retained evidence and 2 GiB scratch.
The ledger retains prior costs and attempts; former phase ceilings become
planning objectives. The proposed W-to-pilot transfer was never applied.

New sources use preselected new pilot/confirmatory identities. The original
301 pilot observations remain preserved and are excluded from new-source
observations. Complete new-source pilot evidence, calibration and its report
fixture remain mandatory. A user-authorized cost override preserves the failed
projection and its violations; it does not waive integrity or aggregate limits.

The unattended executor holds a workspace lock, stops on scientific failure
without retry/reseeding, checks custody against the global budget and records
incomplete preservation honestly. Its two custody mirrors include the report
log. The optional owned-backup pause checks process identity and resumes on
ordinary stop/failure. Source binding, technical-report identity and custody
budget findings were corrected before the final gate.

This act records the state before operational launch. It claims no S3 PASS,
scientific completion, full-campaign feasibility or external audit. The old STAT
remains held; publication and merge remain separately authorized actions.
