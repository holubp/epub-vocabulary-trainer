# EPUB Vocabulary Trainer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans for native execution or superpowers:subagent-driven-development if the user selects it. Steps use checkbox (`- [ ]`) syntax. Confirm the plan before writing product code.

**Goal:** Prepare a complete foreign-language EPUB in one Codex job and then read and practise vocabulary from it in a local browser offline.

**Architecture:** Python extracts a versioned source from the EPUB and packages it for Codex. Codex writes a shared dictionary and contextual links in two passes, with Python assembling and validating editable annotations before ingestion. A loopback Python server reads the original EPUB and a compiled SQLite index, stores study progress separately, and serves the Read, Vocabulary and Practice views.

**Tech Stack:** Python 3.11+, SQLite, Python `unittest`, HTML/CSS and plain browser JavaScript. Standard Library for CLI, ZIP, XML, JSON, HTTP and persistence. Candidate pins for the first execution checks are [html5lib 1.1](https://pypi.org/project/html5lib/1.1/), [fastjsonschema 2.22.3](https://pypi.org/project/fastjsonschema/2.22.3/) and [uniseg 0.10.1](https://pypi.org/project/uniseg/0.10.1/). Check importability, licenses, transitive dependencies and portability before locking them.

**Spec:** [Reader and trainer design](../specs/2026-11-26-epub-vocabulary-reader-design.md) and [R01–R26](../requirements-ledger.md).

**Status:** Implementation plan ready for user review. Product implementation and full-book acceptance are pending.

## Global constraints

- Preparation runs in **Codex**. Start with GPT-6.2 Sol High at Standard speed for the pilot, record the actual settings where visible, and use the user's selected Codex model for later runs. Reading and training run offline on the same device as the Python server.
- A single user-started job handles the **whole book**. Internal work batches, tool calls, saved progress and validation repairs are part of that job. The user never has to feed chapters one by one. A run that needs another manual prompt to continue remains a partial run for this acceptance check.
- German/Czech is the pilot. Language tags, segmentation, grammar, grading and per-book state use the configured pair throughout. The generic path supports text without space-separated words and words from another language within a passage.
- Keep one shared compact grammar record per lexical/grammatical identity. Make every lexical unit clickable, with the meaning and grammatical form in its sentence. Preserve the original EPUB text, readable structure and local illustrations.
- The authoritative annotations are editable UTF-8 JSON/JSON Lines. Ingest validates ZIP and directory inputs by the same rules. Serve takes the original EPUB and a validated index. Runtime never requires network assets, an LLM or credentials.
- Target Android/Termux, native Windows, Windows/Cygwin and Linux. Support pointer, keyboard and touch at desktop and mobile widths. Public Python commands have short and long options, including help, verbose and debug.
- Store real book files and everything derived from them only under ignored `private/`. Use independently authored synthetic sources, annotations and benchmark loads for repository fixtures. Git status, ignore checks, index and relevant history are part of the private-data gate. No install, commit, push or external transfer is authorized by this planning turn.
- Implement in dependency order. Run each task's test before its implementation and again after it. Review each resulting change and reuse already valid evidence. Commit only when authorized, after inspecting the scoped paths and private-data boundary.

## Decisions to review with this plan

The user selected Codex for preparation. The first Codex excerpt completed from saved work. That supports using Codex for the next trial. The actual one-job whole-book test is Task 3 and gates real pilot ingestion and release. The user authorized annotation and application coding in parallel.

- **Compact grammar.** For German, keep the infinitive, first-person singular present/past, past participle and perfect auxiliary for verbs, with separability/reflexivity where applicable. For nouns give the article and gender. Require a short irregularity note when relevant. Include an exceptional form only when the principal parts omit an irregularity the learner needs to see. Explicitly marked plural-only nouns have article `die` and no singular gender. Use a synthetic plural-only noun such as *Ferien* to check the article rule and keep its contextual phrase explanation.
- **What can be practised.** Give each trainable sense/phrase both direction bundles. Offer standalone practice when a canonical typed target can be justified. Names with no independent target, grammatical components with no standalone equivalent, and components best learned in a whole expression remain clickable and in the chapter vocabulary. Record a short reason from a fixed list and link the related phrase if present. Display a plain explanation in the vocabulary view and offer any linked trainable phrase separately. An unresolved lexical sense, unclear translation, or ambiguous practice cue is an issue to resolve, rather than a reason to remove a valid card. A confirmed source oddity retains the source spelling and a labelled explanation; never invent a target for it.
- **Keep model work linguistic.** Let Python propose boundaries and calculate offsets for the German pilot, expand two practice directions and masks from declared examples and dependencies, identify repeated records, and calculate all counts and hashes. Codex chooses the meanings, grammatical features, phrase components, and any clues needed to distinguish answers. Use short glosses and note added context where it helps. For the generic path Codex can supply or correct source ranges; Python never guesses a missing meaning or an agreement relation.
- **Runtime defaults.** Adopt the design's proposed English UI, one learner per progress file, native platform application-data location, closed-server copy, and reflowable EPUB 2/3 scope. Adopt the design's proposed direction-specific scheduler, retry rules, immutable index generations and explicit reconciliation as the initial implementation. Confirm these and the choices above in the plan review.

## Review focus

| Risk | Expected behaviour and owning check |
| --- | --- |
| Both passes stop after the same subset | Checkpoint reports paragraphs still pending once. Complete validation rejects promotion. A finished run must cover every source paragraph. T02/T03. |
| A mid-sentence text block leaves too little context to pick the original preposition | Select complete context across blocks. Test a split utterance with agreeing determiner/adjectives and a separate repeated target. T02/T07. |
| A plural-only German word, fused article or grammatical component is mistaken for a standalone quiz target | Keep contextual help and phrase links. Enforce number and article/gender rules on trainable entries. T02/T07. |
| A reimport is safe for the default progress file but breaks an explicitly selected one | Check the actual file before opening the reader. Preview differences and reconcile to a new file while retaining both inputs. T04/T09. |
| Keyboard/touch navigation competes with selection, pinch zoom, links, or a stale practice response | Verify focus return, native gestures, chapter/footnote navigation and cancellation in real browsers and through concurrent requests. T08/T10/T11. |

## File map

The package lives at `epub_vocab/` so `python -m epub_vocab` works from the repository root and after installation. `contracts/` and `web/` below are package directories and must be included in distributions.

| Path | Responsibility |
| --- | --- |
| `pyproject.toml`, `README.md`, `epub_vocab/__main__.py`, `epub_vocab/models.py` | Package metadata, setup, command dispatch, shared boundary types. |
| `epub_vocab/epub.py`, `epub_vocab/source.py`, `epub_vocab/archive.py` | Bounded local archive reads, safe book structure, canonical source and chapter ownership. |
| `epub_vocab/contracts/`, `epub_vocab/prepare.py`, `epub_vocab/annotations.py`, `epub_vocab/codex_task.py` | Versioned interchange records, generated schema checks, portable Codex package, assembly and validation. |
| `epub_vocab/index.py`, `epub_vocab/locking.py`, `epub_vocab/progress.py`, `epub_vocab/reconcile.py` | Immutable indexes, ownership locks, progress transactions and correction workflow. |
| `epub_vocab/server.py`, `epub_vocab/grade.py`, `epub_vocab/practice.py`, `epub_vocab/schedule.py` | Loopback API, canonical answers, practice sessions and scheduling. |
| `epub_vocab/web/index.html`, `epub_vocab/web/reader.js`, `epub_vocab/web/study.js`, `epub_vocab/web/app.css` | Local browser assets, interaction and responsive layout. |
| `tests/__init__.py`, `tests/fixtures/`, `tests/test_*.py`, `tests/browser/reader.spec.mjs` | Original synthetic fixtures and automated checks. Browser tooling is test-only. |
| `docs/annotation-format.md`, `docs/acceptance.md` | Published interchange contract and reproducible acceptance matrix. Actual private evidence stays in `private/`. |

## Stage 1: prove preparation at book scale

### T01. Extract the book and freeze source positions

**Files:** `pyproject.toml`, `epub_vocab/{__main__,models,archive,epub,source}.py`, `tests/test_extraction.py`, `tests/fixtures/`, `README.md`.

**Interfaces:** `extract_book(path: Path) -> SourceBook` returns EPUB SHA-256, extraction version, resources, blocks, navigation, ownership ranges and study links. `make_manifest(book: SourceBook, source_tag: str, base_tag: str, lineage: str) -> SourceManifest` records the ordered input data. `read_members(path: Path, limits: ArchiveLimits) -> SafeMembers` exposes bounded reads by validated relative path.

- [ ] Write extraction tests using authored EPUB 2 and EPUB 3 with duplicate and nested navigation targets, preface, supplementary text, a linked footnote studied in two chapters, inline emphasis and an image. Assert that every included position has one owner, the footnote is stored once, and `auf<em>bauen</em>` yields contiguous canonical text with a mapping to both original text-node segments. Check a fixture with no usable navigation. Anchor: `test_linked_footnote_has_one_owner`, `assert len(note_owner_ids) == 1 and len(note_study_chapter_ids) == 2`.
- [ ] Add cases for NBSP/soft hyphen/entity decoding, decomposed Umlaut, code-point offsets, correct right-to-left order, non-ASCII paths, malformed ZIP/XML, and a required unsupported resource. Assert original display text round-trips, remote/unsafe content is excluded or diagnosed, and extraction fails with a source location when required content cannot be read.
- [ ] Run `python -m unittest tests.test_extraction -v`. Observe failures for unavailable extraction and source mapping.
- [ ] Implement extraction with bounded ZIP entry/expanded byte limits, local reference resolution, strict no-entity XML for package/navigation, and HTML parsing followed by an explicit allowlist. Preserve source text and markup anchors while computing NFC canonical text. Remove formatting soft hyphens only from canonical lookup text and retain the rendering mapping. Store half-open code-point offsets, exact block hashes and grapheme boundaries in the immutable manifest. The boundary data comes from pinned Unicode segmentation and is recomputed on local re-extraction. Derive owner ranges separately from the navigation tree. Source IDs depend on source locations and extraction version.
- [ ] Re-run the test command. Check the candidate Python/dependency versions on available runtimes before locking. Preserve Python 3.11+ as the floor, record the verified versions, and keep unsupported runtimes open in T11.
- [ ] Document source preparation setup and limitations in `README.md`.

### T02. Build the Codex package, interchange and validator

**Files:** `epub_vocab/{prepare,annotations,codex_task}.py`, `epub_vocab/contracts/`, `epub_vocab/__main__.py`, `docs/annotation-format.md`, `tests/test_interchange.py`, `tests/test_codex_package.py`.

**Interfaces:** `build_package(book: SourceBook, manifest: SourceManifest, out: Path) -> None`; `snapshot_response(path: Path) -> ResponseSnapshot`; `validate_response(manifest: SourceManifest, response: ResponseSnapshot) -> ValidationReport`; `checked_response(manifest: SourceManifest, response: ResponseSnapshot) -> CheckedResponse` returns only after complete validation. `assemble(manifest: SourceManifest, records: DraftRecords) -> ResponseSnapshot` calculates deterministic fields and keeps incomplete work separate.

- [ ] Write tests for same-result ZIP/directory input and identical results from generated and installed validators. Check wrong source hash, duplicate paths/keys, symlinks, corrupt or truncated files, nonfinite JSON, unsupported versions, changed inputs during snapshot, conflicting IDs, missing links, gaps and overlaps. Reject coverage that labels letters as punctuation, splits graphemes, omits function words, or substitutes placeholder analyses. Check that a saved partial run lists pending paragraphs together and fails complete validation. Anchor: `test_partial_response_cannot_promote`, `assert report.pending_blocks == ["b2"] and report.complete is False`.
- [ ] Test a synthetic German/Czech reference set containing a split verb and a matching ordinary particle, fused article/preposition, overlap of phrases, repeated sense uses, late dictionary repair, irregular verb, plural-only noun, and an article with a grammatical explanation but no standalone answer. Assert exact source ranges, one shared grammar reference, two records for each trainable sense, and real lookup for each reading-only entry. Verify a multi-block context contains the whole example sentence.
- [ ] Test a reviewed Japanese no-space passage with mixed script and a French contraction. Add Unicode combining/RTL input and alternate profile conventions. Assert complete segmentation, exact display, code-switch tags, and separate components without fictitious substring offsets. Use only author-created fixtures.
- [ ] Run `python -m unittest tests.test_interchange tests.test_codex_package -v` to observe the missing package/validation failures.
- [ ] Implement the records below. Use closed, versioned Draft 7 schemas owned by the project. Disable default insertion and external references. Ship generated schema checks and semantic validation runnable with standard Python in the package; the trusted source manifest carries grapheme boundary data so the standalone semantic check can enforce it without requiring an installation. Use the same semantic validation module for both runners. Local validate/ingest compare manifest and boundaries to fresh extraction. Validate one stable snapshot, with bounded JSONL records and temporary indexed storage for cross-references at book scale.
- [ ] Implement `prepare -b/--book -s/--source-language -t/--base-language -o/--output` and `validate -b/--book -r/--response` with optional report. If EPUB source language is unambiguous it may supply the source default. Package instructions name the Codex commands and describe language metadata, examples and coverage diagnostics. Package `task.py` exposes `status`, `assemble` and `validate`; all their options have short/long forms. Status computes missing work from actual saved records and lists missing paragraph IDs in source order. Add `next -w/--work-dir -k/--block-limit` to print a bounded batch of IDs and surrounding context from the prepared source. Resume from the saved registry and completed block records. Assemble produces a transport ZIP only from a completed validated snapshot. Retain partial records and their readable progress report as a checkpoint.
- [ ] Re-run both test modules. Run the standalone validator in a clean temporary directory without project imports or network access and compare reports byte-for-byte after normalizing paths. Verify help/verbose/debug, shell-safe paths, and exit statuses.

The format uses `manifest.json`, `blocks.jsonl` and chapter/resource data for the source. The response has `manifest.json`, a nonexecutable `profiles.json` inventory and the record streams below. IDs are opaque, except immutable source anchors may use derived IDs. Counts and fingerprints are recomputed by Python. Each release gets an explicit format version.

| Stream | Required record data |
| --- | --- |
| `surfaces.jsonl` | ID, block ID, half-open start/end, lexical/punctuation-or-symbol/space class, optional language override. Exact text comes from the source. |
| `grammar.jsonl`, `lexemes.jsonl` | Grammar ID, language, labelled principal forms/features, number, article/gender if applicable, irregularity note and reason when unavailable. Lexeme ID, language, lemma, part of speech and grammar ID. Identical grammar for uses of a lemma can be referenced from more than one lexical role. |
| `senses.jsonl`, `groups.jsonl`, `components.jsonl` | Sense ID, lexeme ID, gloss/translation and target eligibility. Group ID, ordered surface IDs and component IDs. Each component gives the lexeme/sense, surface memberships/roles, bounded local form features and any contextual note. Fused components may share a surface. |
| `phrases.jsonl`, `phrase-uses.jsonl`, `reviewed-blocks.jsonl` | Phrase ID, source form and base meaning, target eligibility. Phrase use ID, phrase ID, exact ordered surface/component references. Block review stores its ID after contextual phrase examination, including when the list is empty. |
| `practice.jsonl` | Entry ID/type, direction, exact canonical targets/allowed orthographic variants and gender contract, learner-visible cue/context, explicit article/dependent/split-component masks and example link, learning fingerprint and prompt revision. Derived fields are assembled locally from source entry, language inventory and model choices. |

The Codex draft holds decisions for those records without repeated derived fields. Codex chooses the contextual analysis and example/mask anchors. Python fills coordinates from selected source candidates, expands exact masks and targets, and supplies the manifest counts. Readable explanations reuse shared text where appropriate. A response for a different language pair or source version cannot reuse this source lineage by matching incidental IDs. A correction preserves the exported lineage and explicit entry IDs.

### T03. Gate real pilot ingestion and release on one whole-book Codex trial

**Files:** `docs/acceptance.md` for the procedure. Source, returned data, measurements, reports and repair notes under `private/` only.

**Interfaces:** Use T01/T02 commands with a locally accessible representative full-length pilot EPUB. Keep the final checked response and report for T04 and T11.

- [ ] Run the same toolchain on synthetic fixtures and the private excerpt. Verify that the aggregate pending report distinguishes missing work from malformed records. Verify the final fixture result contains every source word and complete phrase review.
- [ ] Prepare the complete private EPUB and start one Codex job with the source, full task and no existing human-curated annotations for that book. Use internal batches with stable block IDs, a resumable local work queue and one shared dictionary across batches. Record the actual model/effort/speed where verified. The model completes dictionary discovery and then contextual linking, with registry repairs if needed. Python reconciles every paragraph, assembled response and both trainable practice directions.
- [ ] Require a complete returned data set from that job, zero structural errors, and a linguistic sample from at least five separated sections with at least ten groups per section, plus difficult split/fused forms, names, irregularities, idioms, prompt ambiguity and plural-only cases where present. Record findings and repairs with their source IDs, including if a category is absent. Counters are evidence of coverage; the linguistic sample is evidence of reviewed choices.
- [ ] Record total size, elapsed wall time, job boundary/tool limits, storage, counts, reported usage if available, and the reason for any incomplete run. If Codex cannot complete the whole book in one job, keep the checkpoint and report the blocker before ingesting the pilot. A passing excerpt, synthetic scale result, or aggregation across separately user-started jobs does not pass this gate.

## Stage 2: deliver offline reading and practice

### T04. Ingest a checked response and retain immutable indexes

**Files:** `epub_vocab/{index,locking,__main__}.py`, `tests/test_index.py`.

**Interfaces:** `ingest(book: Path, response: Path, output: Path, *, force: bool = False) -> Generation`; `open_index(book: SourceBook, path: Path) -> IndexReader`; read methods `chapter(chapter_id)`, `lookup(surface_id)`, `vocabulary(chapter_id: str | None)` and `practice_bundle(entry_id, direction)`. `index_lease(path, shared: bool)` uses an operating-system process lock and canonical path.

- [ ] Add tests that compile a correct response into a readable SQLite index and refuse a wrong-book index, unsafe member or damaged response. Assert only one shared grammar row spans multiple senses/occurrences, and chapter lookups use only owning and note-associated records. Inject failure before promotion and verify the previous index and every progress file byte-for-byte. Anchor: `test_failed_promotion_preserves_generation`, `assert live_index.read_bytes() == original_index_bytes`.
- [ ] Test `--force` while readers hold generation leases, then with all readers stopped. Assert busy is reported, a stopped-server replacement retains the exact previous generation, and a concurrent process cannot open a partially promoted file.
- [ ] Run `python -m unittest tests.test_index -v` to observe missing ingestion/locking behaviour.
- [ ] Implement validation inside ingestion, versioned SQLite tables with foreign keys and indexed source, chapter, entry and mask references. Compile into a verified temporary file on the destination filesystem, close/sync and atomically promote. Retain previous generation by hash on explicit replacement, and keep an index open read-only for the lease lifetime. Verify actual process lock behavior instead of testing stale PID markers. On platforms or locations where reliable locking is unavailable, reject the location with a useful diagnostic.
- [ ] Run the same test module and add `ingest -b -r -o [-f/--force]` and `validate -b -i/--index`. Require exactly one of `-r` or `-i` on validate.

### T05. Open a local reading session and protect the browser boundary

**Files:** `epub_vocab/{server,progress,__main__}.py`, `epub_vocab/web/`, `tests/test_server.py`.

**Interfaces:** `serve(book: Path, index: Path, progress: Path | None, port: int) -> int`; `ProgressStore.open(path, generation) -> ProgressStore` checks namespace and fingerprints under an exclusive process lock. API `GET /api/book`, `GET /api/chapters/{id}`, `GET /api/lookup/{surface_id}`, `PUT /api/position`. Reading position records chapter, block and within-block source offset.

- [ ] Write loopback integration tests for browser URL, correct book/chapter/lookup, resume after restart, port conflict, wrong book and wrong progress path. Exercise invalid Host/Origin, cross-origin mutation and resource escape, and assert a markup/style/script fixture renders only trusted structure. Request both a fused item and either component of a split verb. Anchor: `test_cross_origin_write_is_rejected`, `assert response.status == 403 and current_position == original_position`.
- [ ] Run `python -m unittest tests.test_server -v` for the missing server behaviour.
- [ ] Implement `serve -b -i [-u/--user-data] [-p/--port]` with default port 8765. Bind only `127.0.0.1`, print full URL and actual progress path. Default progress by study namespace to Android/Termux private application data, Linux/Cygwin user application data, or native Windows local application data. Check actual selected path before opening. Enforce a per-file process lock, pin the index lease, keep reads/transactions scoped, and close on shutdown. Allow only explicit routes, manifest resources and local assets. Serve plain structured content and use DOM text APIs for book/help text. Require matching Host and Origin for JSON writes; GET has no mutation. Do not expose a directory browser or any user-selected file through an HTTP path.
- [ ] Re-run the module and start a sample session with external networking off. Reader exposes chapter navigation, position and lookup with only localhost requests.

### T06. Save book vocabulary and review by chapter

**Files:** `epub_vocab/{progress,server}.py`, `epub_vocab/web/{reader,study}.js`, `tests/test_vocabulary.py`.

**Interfaces:** `set_selection(entry_id, state, operation_id) -> Selection`; `list_vocabulary(chapter_id, state_filter) -> list[VocabularyEntry]`; `GET /api/vocabulary` and `PUT /api/selection`. State and immutable selection events are scoped by the study namespace.

- [ ] Test word/phrase saves independently, a fused component, two senses of one spelling, a footnote referenced by multiple chapters, idempotent operations, and the same spelling in a second book. Assert chapter lists include unreviewed, saved and Known with no duplicate cards; selection appears in all chapters that use that entry.
- [ ] Run `python -m unittest tests.test_vocabulary -v` for the missing transitions. Anchor: `test_word_and_phrase_selection_are_independent`, `assert states == {"word": "to_practise", "phrase": "unreviewed"}`.
- [ ] Implement states `unreviewed`, `to_practise`, `known`. Save by selecting the displayed translation/explanation. Chapter vocabulary lets the user mark familiar entries Known or select an entry to practise. Add per-entry selection revisions and persist explicit events in one transaction. Expose displayable reason and linked phrase for a reading-only entry. Known entries hide from practice until explicitly selected.
- [ ] Re-run and verify consistent saved state in reader and vocabulary view across two tabs and a server restart.

### T07. Deliver both typed directions and random practice

**Files:** `epub_vocab/{grade,practice,progress,server}.py`, `epub_vocab/web/study.js`, `tests/test_practice.py`.

**Interfaces:** `grade(bundle: PracticeBundle, text: str, gender: str | None) -> Grade`; `issue_card(session: Session, now: datetime) -> VisibleCard | PoolStatus`; `submit(attempt_id, operation_id, answer, gender, outcome) -> Feedback`. APIs `POST /api/practice/session`, `POST /api/practice/next`, `POST /api/practice/submit`. The first two only return learner-visible data and an opaque attempt ID.

- [ ] Add failing tests for German/Czech canonical noun/article and Czech gender, wrong article, wrong case/accents/ß, accepted NFC/whitespace and explicit spelling variants, wrong synonyms, infinitives and a verb in a language without infinitives. Check a French or other non-pilot profile through both directions plus a generic inventory. Assert no answer or gender in the visible payload. Anchor: `test_german_noun_requires_article`, `assert results == {"der Wald": "correct", "Wald": "wrong", "das Wald": "wrong"}`.
- [ ] Test two equal translations needing different source answers, fused and split targets, repeated forms, a determiner separated by adjectives, and a source sentence continued in a different block. Test identical visible prompts with different answers fail preparation. Assert a cloze only shows fully masked targets and the selected context gives a meaningful distinction in reviewed fixtures.
- [ ] Run `python -m unittest tests.test_practice -v` and confirm the failure before implementation.
- [ ] Build random rounds over chapter/all and saved/all-not-Known pools. Shuffle without replacement, skip entries whose eligibility changed, and recheck at submission. Keep response text and optional gender input distinct, and show the expected answer only after submitting or revealing. Use source-language context/cues for source-to-base and base-language cues with optional masked source context for base-to-source. Both keyboard and device dictation write to the same ordinary text field. A result captures the learning fingerprint, prompt revision, explicit selection revision and result revision and advances or cancels in one transaction.
- [ ] Re-run the test module. Verify the concurrent distinct attempts, duplicate operations, stale displayed/queued cards after Known, and first accepted unreviewed attempt transitioning to To practise only if the explicit selection revision still matches.

### T08. Schedule adaptive practice with one shared result transition

**Files:** `epub_vocab/{schedule,practice,progress}.py`, `epub_vocab/web/study.js`, `tests/test_schedule.py`, `tests/test_practice.py`.

**Interfaces:** `apply_result(state: ScheduleState, result: AcceptedResult, now: datetime) -> ScheduleState`; `choose_adaptive(pool: EligiblePool, state: SessionState, now: datetime, rng: Random) -> Choice`. Storage invokes the transition inside the same transaction as result acceptance.

- [ ] Add fake-clock/random tests for intervals of 10 minutes, 1/3/7/14/30 days, a two-minute error due time, a two-other-card retry (one in a two-entry pool), one/zero-entry behavior, early correct random/extra answers, new/review fairness, weighted extras, concurrent attempts and Known actions. Assert an early correct result records the attempt and that only due/new/authorized-retry correct answers advance the interval. Verify histories are independent by direction and survive restart. Anchor: `test_early_correct_review_preserves_schedule`, `assert (after.streak, after.due_at) == (before.streak, before.due_at)`.
- [ ] Run `python -m unittest tests.test_schedule tests.test_practice -v` and observe the missing adaptive transition.
- [ ] Implement the exact interval and retry rules from the design. Interleave at most two due/authorized retry cards before a new card when both exist, prefer earliest due among reviews, and avoid immediate repeats when an alternative exists. Offer extra practice when the adaptive pool has no available card and show next due time. Extra practice uses positive inverse-interval weights; early successes use the shared rule.
- [ ] Re-run both modules. Check that cancellation does not change scheduling or use up a retry, later Known selections win, and identical submissions are idempotent under restart and two tabs.

### T09. Correct annotations and reconcile progress safely

**Files:** `epub_vocab/{reconcile,progress,index,__main__}.py`, `docs/annotation-format.md`, `README.md`, `tests/test_reconcile.py`.

**Interfaces:** `compare_progress(old: Generation, new: Generation, progress: Path, mapping: Path | None) -> CompatibilityReport`; `reconcile(report: CompatibilityReport, output: Path, *, accept_resets: bool) -> None`. Server reads the same compatibility contract at startup under locks.

- [ ] Test editing a UTF-8 sense or grammatical form, validating from a directory, ingesting and opening the corrected reading help. Test presentation-only change preserving due and history, an answer or article change on a chosen external progress path, changed language pair, identity split/merge, wrong lineage/IDs, and attempted replacement with a running server. Assert reports list effects before writing, outputs never overwrite inputs, and a failed change leaves the prior generation usable.
- [ ] Run `python -m unittest tests.test_reconcile -v` and verify the missing compatibility implementation. Anchor: `test_preview_never_mutates_input_progress`, `assert input_progress.read_bytes() == original_progress_bytes and not output.exists()`.
- [ ] Implement separate source/namespace, stable entry identities, learning fingerprints and prompt revisions. Keep presentation-only updates compatible. For changed learning content, preserve Known, explicit selections and immutable history while resetting only affected schedules after acceptance. Identity splits/merges require explicit old/new entry mapping and resulting selection states. Refuse cross-language/source reconciliation; new source/pair starts new study data. Acquire the same index/progress locks before writing a new file. Verify that the input fingerprints still match the preview report. Refuse a stale preview and print the updated differences.
- [ ] Re-run the suite. Document `reconcile -i -n/--new-index -u [-m/--mapping] [-o/--output -a/--accept-learning-resets]`, preview by default, and closed-server backup/copy. Demonstrate a failed correction and a successful reimport without another Codex run.

## Stage 3: verify the user experience and release evidence

### T10. Complete laptop, phone and tablet interaction

**Files:** `epub_vocab/web/{index.html,reader.js,study.js,app.css}`, `tests/browser/reader.spec.mjs`, `docs/acceptance.md`.

**Interfaces:** Uses T05–T08 routes. Preserve stable source position between Read, Vocabulary and Practice.

- [ ] Write browser checks for hover and pinning, click to save both a sense and phrase, inline split/fused lookup, chapter/jump/footnote navigation, all words reachable by keyboard, focus return, a collapsed mobile panel, text resize, rotation, touch targets and available answer controls after keyboard opening. Test no asset request leaves loopback. Anchor: `Escape restores the originating word`, `await expect(word).toBeFocused()`.
- [ ] Run `npx --no-install playwright test tests/browser/reader.spec.mjs` in an authorized test environment. Observe missing behaviours and record browser build/viewport.
- [ ] Implement the approved Read, Vocabulary and Practice layout. Wide screens use an adjacent explanation. Narrow screens use a scrollable bottom panel with close and focus return. Use one reader Tab stop, Enter and arrows for word navigation, and Escape to restore focus. Provide distinct lookup/navigation for words within links. Keep native text selection, long press, pinch zoom and embedded scrolling. Use a clear horizontal swipe threshold with a button equivalent. Ensure application controls are at least 44 CSS pixels, with visible focus and contrast.
- [ ] Re-run browser checks. Test real pointer/keyboard on desktop and tap/swipe, virtual keyboard and device speech-to-text on Android, recording which behaviors were actually exercised.

### T11. Run acceptance and preserve reproducible evidence

**Files:** `docs/acceptance.md`, `README.md`, `tests/test_cli.py`, `tests/test_end_to_end.py`. Real data and measurement files remain private.

**Interfaces:** Exercise the installed package and the five public commands `prepare`, `validate`, `ingest`, `serve`, `reconcile` plus the standalone tool and its documented controls.

- [ ] Add an end-to-end synthetic EPUB flow and a second actual language pair fixture through prepare/import/lookup/both practice directions, using a reviewed Japanese/English fixture through the generic path (e.g. `猫は本を読む。`, with `読む` as the canonical verb target). Test Unicode, short/long alias parity including root/subcommand `-h/-V/-v/-d`, paths with spaces and non-ASCII, quiet/debug logs without dumping book text, empty pools, invalid ports, read-only locations and interrupted writes. Exit codes are 0 success, 2 usage, 3 invalid data and 4 runtime/I/O.
- [ ] Run `python -m unittest discover -s tests -v` and the browser suite. Connect to the completed private full-book index from T03 using the original EPUB. Exercise multiple chapters, linked footnotes and training with external network disconnected. Measure source/annotation/index sizes and counts, import/startup latency, peak memory, cached lookup and chapter change on named hardware. Record actual values and compare with the design's proposed targets of 200 ms lookup and 2 s chapter change. Anchor: `test_configured_pair_round_trips`, `assert first_card.target_language == "en" and reverse_card.target_language == "ja"`.
- [ ] Run native checks on Windows, Cygwin, Linux, and Android/Termux. Record Python, browser, filesystem, lock contention, journal mode, interrupted write recovery, two-tab behavior, closed-server backup/restore and index replacement. Unsupported shared storage gets a diagnostic and a working private application-data default. Mark unavailable environments and evidence gaps explicitly.
- [ ] Review all implementation paths against the source/namespace/coverage and no-network contracts. Inspect the complete task delta including relevant untracked files, confirm no private paths or derived data are in Git, and obtain one independent Sol 6.2 medium completion audit (High if a material risk warrants it). Fix in-scope findings and rerun affected checks. Release readiness requires the whole-book, offline, platform and browser evidence.

## Requirement coverage and execution handoff

| Requirement | Tasks and evidence |
| --- | --- |
| R01 | T01–T02, T07, T11: tags, generic schema/segmentation, extra pair through both directions. |
| R02 | T02, T05, T10: complete coverage, lookup, split/fused words, phrases and input parity. |
| R03, R04 | T02, T04, T05: contextual form, compact principal forms, shared grammar and noun cases. |
| R05, R06 | T06, T07: word/phrase saves, chapter review, whole-book or chapter practice pools. |
| R07, R08, R09 | T07, T08, T10: both typed directions, random/adaptive behavior, book targets, dictation input. |
| R10, R11, R12 | T05, T10, T11: loopback/offline, all input methods and four native runtime targets. |
| R13, R14, R17, R26 | T01–T03, T11: one whole-book Codex job with file tools, two passes, complete private pilot and scale evidence. |
| R15, R16 | T02, T04–T05, T09, T11: validated pair, import and command option/exit parity. |
| R18, R22 | T04, T06–T09: book/language isolation, Known invalidation and progress across edits. |
| R19, R20, R21, R23 | T02, T06–T07, T10: independent phrase saves, strict grading, noun targets and hidden answers. |
| R24 | T02, T04, T09: text corrections, ZIP/directory parity, reimport and reconciliation. |
| R25 | T03, T11 and every Git review: ignored private source and every derivative. |

Recommend native execution with one independent completion audit. Preparation and validation share a contract, and the early whole-book gate determines the rest of the work. Review this plan, including the proposed treatment of entries without standalone practice targets, before starting T01.
