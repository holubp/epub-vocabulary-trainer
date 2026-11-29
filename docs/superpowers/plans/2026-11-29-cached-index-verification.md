# Cached index verification implementation plan

The design is in [Cached verification when opening a book](../specs/2026-11-29-cached-index-verification-design.md).

- [x] Add regression tests for a first open, reuse, forced full checks, version changes, invalid records, changed files, and EPUB mismatches. The initial tests failed because the cache entry point was missing.
- [x] Keep the read-only SQLite session and shared index lease. Publish a local record atomically after full verification. Confirm file identity around opening and verification.
- [x] Wire the cache and `-F` through both serving paths. Cover CLI behavior and document the storage and fallback behavior in the README.
- [x] Verify with isolated private pilot progress. Library mount took 13.3 seconds on first open and 3.9 seconds after restart. Single-book startup took 13.5 and 4.2 seconds respectively. Both force flags ran full verification. The pilot index bytes matched before and after.
- [x] Run regressions and close the Astra xhigh review. The full Python suite passed 189 tests, and the JavaScript suite passed 28 tests. The independent follow-up verified that a previous progress file survives cache-path collisions and that receipt flush failure still runs the full check.
