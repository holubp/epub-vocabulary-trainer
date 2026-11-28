# Book Library Implementation Plan

> For agentic workers, use superpowers:executing-plans for inline execution. Keep the checklist with test evidence.

**Goal:** Open and switch between prepared books from a local folder, with a book overview and alphabetical vocabulary.

**Architecture:** Discover local pairs by the index's EPUB hash. Reuse the existing validated study session behind book-specific routes and preserve the single-book CLI. Use the existing reader and practice views for the overview shortcuts.

**Tech stack:** Python standard library, SQLite, plain JavaScript and CSS.

**Spec:** [Book library and overview](../specs/2026-11-28-book-library-design.md).

## Tasks

- [x] Add a failing integration test for both library flags, renamed indexes, distinct books and book-specific selection. Implement indexed folder discovery and lazy validated sessions.
- [x] Add failing script tests for library-prefixed navigation, whole-book practice and alphabetical vocabulary. Implement overview navigation and wire its shortcuts to existing controls.
- [x] Verify unknown book paths, unusable indexes, compatible retained revisions and recovery from a corrupt duplicate. Run regression suites and document both invocation forms.

## Verification

- Android/Termux passed all 152 Python tests and 24 scripted JavaScript tests.
  The offline wheel contains the new server and browser assets.
- The existing single-book command served the updated overview, its three
  shortcuts and a saved chapter URL against the validated full pilot using
  isolated test progress. The pilot and its measurements stay under ignored
  private storage.
- Independent review reproduced retention, duplicate discovery and practice
  session bugs. The targeted recheck passed all four library tests after
  the repairs.
- The Playwright test file passed syntax validation. Browser execution is
  pending because the runner and browser are unavailable in this environment.

## Review focus

Retain loopback and origin checking on every route. Reject symlinks outside the scan and avoid exposing local paths in browser responses. Keep old previews and chapter bookmarks reachable. Distinguish editions in the library, using existing progress compatibility checks. Test simultaneous requests and permit switching index revisions within a study namespace only when they are compatible with its progress.
