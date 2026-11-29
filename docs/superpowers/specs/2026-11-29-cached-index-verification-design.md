# Cached verification when opening a book

The first full check of an EPUB and index establishes a local record of verification. Subsequent server launches can reuse that record after checking the exact index file bytes and the EPUB identity. This applies to both a single book and a selected book in library mode.

## Approaches

- Cached full verification works with existing indexes and detects byte changes across restarts. A direct SHA-256 scan of the pilot index took about half a second on Android. This is the chosen default.
- Full verification on every launch is available with `serve -F` or `serve --full-verify`. The existing `validate -b BOOK -i INDEX` command also performs a full check.
- Per-chapter and shared-vocabulary checksums would require a new checksum manifest and verification along each query path. Cached verification meets the restart goal with the existing index format.

## Behavior

- Reuse a successful verification only when the index file SHA-256, EPUB identity, index revision, validator version, and SQLite version match. Store the verification record separately from the index and learner progress, in the local application data directory or under the repository's ignored `private/` directory for private inputs. Publish records atomically. Missing, unreadable, or invalid records use full verification. A cache write failure leaves the validated book usable.
- Hold the existing shared index lease during verification and for the lifetime of the open session. Check file identity around hashing and SQLite opening. Before recording a full verification, confirm that the verified file remained stable. If the file changes during verification, reject that open without publishing a record. The cache is intended for app-managed immutable indexes. Keep its storage local and treat write access to it as write access to verification state.
- On a full check, run the existing EPUB source binding, SQLite integrity and foreign-key checks, and canonical content checksum. Serialize receipt use and updates with a file lease. If another process is checking the same index, report that the open can be retried. Forced verification revokes the matching record before checking, then publishes a fresh record on success. Increment the validator version when a new validation rule invalidates previous results.
- On a cache hit, continue opening the EPUB, checking index metadata and revision, and checking study progress compatibility. Later requests reuse the mounted book. Explain the verification path in verbose and debug output without including book contents.

## Acceptance

Exercise first open, reuse after restart, forced full verification, rejection after file changes, version invalidation, cache failure, EPUB mismatch, and both server entry points. Measure first open and cached open with the same private pilot data and isolated progress. Report server timings separately from browser rendering.
