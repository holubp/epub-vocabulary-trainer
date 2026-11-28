# EPUB vocabulary reader: requirements ledger

Updated 2026-11-28. T01–T02 passed on Android/Termux. T03 passed on the full private pilot. The real-book Android loopback test passed. Native browser, offline and additional platform checks remain open.
Owner: controller. See the [active goal checkpoint](goals/2026-11-27-epub-vocabulary-trainer.md).

## Confirmed requirements

These are the confirmed requirements. The goal checkpoint records verification
status and outstanding acceptance evidence.

| ID | Requirement |
| --- | --- |
| R01 | Multilingual browser-based EPUB reading and vocabulary practice with configurable source/base languages per book. German/Czech are pilot languages only; CLI, schemas, reader, and training must not restrict the application to that pair. Other pairs use the same core workflow. |
| R02 | Every word is clickable and supports contextual translation/explanation, including function words, phrases, and disconnected constructions such as German separable verbs; not merely highlighted sample vocabulary. Equivalent mouse/keyboard/touch lookup is required by R10. |
| R03 | Explain the grammatical form used in the sentence; use compact language-appropriate principal forms, noun article/gender and irregularity warnings instead of full conjugation/declension tables. This later scope supersedes the earlier exhaustive-table choice. Additional exception-form detail remains to confirm. |
| R04 | Generate/store compact grammar once per distinct dictionary word/grammatical identity; occurrences and inflected spellings reference shared entries. |
| R05 | Selecting the translation/explanation saves the vocabulary entry for training. |
| R06 | Per-chapter vocabulary selection works both by saving unfamiliar entries while reading and by reviewing chapter vocabulary and marking known entries. Practice supports a chapter or the whole book. |
| R07 | Random practice with a selected translation direction, initially CZ-DE or DE-CZ. |
| R08 | Adaptive practice reduces the frequency of reliably recalled entries. |
| R09 | Practice answers are typed; device speech-to-text can populate the same field. Targets are book vocabulary, rather than substitute synonyms. Verb answers can be infinitives. |
| R10 | Laptop, tablet, and phone support with mouse/touchpad, keyboard, and touch/gestures. |
| R11 | Local Python server; browser connects to localhost on the same device. |
| R12 | Support Android, Windows including Cygwin, and Linux. |
| R13 | Separate Python preparation tool produces a package for the user’s chosen Codex model, including instructions, output specification/schema, and standalone validation. |
| R14 | Process the entire book in one user-started Codex job. Local tool execution, file generation, internal batches and checkpoints are allowed. Complete book preparation precedes offline reading/practice. |
| R15 | Python validates returned annotation/index data during ingestion. Server is launched from the command line with a particular EPUB and its index. |
| R16 | Every user-invokable Python tool provides short and long option forms, including help, verbose, and debug modes. |
| R17 | Target pilot scale: Myrk by Michael Peinkofer; publisher lists 496 pages. Detailed source measurements stay private. |
| R18 | Vocabulary knowledge and practice history are scoped per book. |
| R19 | Individual words and whole phrases can be saved separately; either or both can be practised. |
| R20 | Strict answer checking for spelling, capitalization, and diacritics; whitespace/Unicode normalization as proposed is accepted. |
| R21 | Noun practice includes article/gender where applicable. German noun production requires the correctly gendered article, rather than accepting a bare noun. |
| R22 | Manually marked known entries disappear from practice until selected again. |
| R23 | Contextual clues, including target-masked sentences, disambiguate practice prompts. |
| R24 | Annotation corrections use editable text files, with validation/reimport; an in-reader editor is not required. Authoritative UTF-8 JSON/JSON Lines files are retained, and validate/ingest accept an extracted directory or transport ZIP. |
| R25 | Real private book fixtures and all derived texts, annotations, samples, and assessment artifacts stay under ignored private/ and must never be staged, committed, or published to GitHub. |
| R26 | Within the single whole-book LLM job, one pass builds shared dictionary entries/compact grammar and another links EPUB occurrences contextually to those entries and meanings. Repair the shared registry when needed without duplicating per-occurrence grammar. |

## Proposals and unresolved decisions

- Selected approach: Python prepares structured chapters with stable text
  identifiers for our own browser reader. Preserve text, headings, emphasis,
  images, and chapter navigation; reader styling may differ from the publisher's
  layout. User's latest selection of option 2 supersedes the earlier option 1.
- Alternative considered: integrate an existing browser EPUB renderer for its
  presentation/navigation support, at the cost of more complex annotation and
  input integration. User chose direct control of text/annotation interaction.
- Proposed format/anchors: immutable source blocks/ranges, response-supplied
  segmentation for arbitrary languages, coverage groups with fused/disconnected
  component analyses, editable JSON/JSON Lines, and a compiled SQLite index.
  The original EPUB and its separate validated index remain server inputs
  (R15). Exact fields remain planning work; there is no mandatory precomputed
  whitespace-word inventory or language-profile allowlist.
- Proposed: distinguish unreviewed, known, and to-practise entries. Exclusion of
  manually marked known entries is now confirmed (R22); the other transitions
  are proposed in the design.
- Proposed: direction-specific adaptive progress, interval schedule, shared
  grading transitions across modes, explicit retry tickets, and transactionally
  versioned results. Known actions invalidate active/queued cards.
- Proposed: namespace-scoped progress in private platform application data,
  immutable retained index generations, and explicit reconciliation into a new
  progress file. Changed learning targets reset affected scheduling only after
  explicit acceptance; identity changes need a mapping. Old history/files and
  manual Known states are retained. These policies await overall approval.
- Proposed runtime defaults: Termux on Android, Python 3.11+, plain browser JS,
  English UI, single learner per progress file, manual closed-server transfer,
  and reflowable EPUB 2/3 presentation support. None has been individually
  approved by the six numbered answers; they await overall design approval.
- Visual companion accepted. User approved the reader/trainer preview's layout
  and clarified every word must be clickable (R02). Preview only annotates
  selected sample words; full coverage is a product requirement. The later
  R20-R24 decisions supersede any conflicting preview defaults. Preview is not
  product implementation.
- Word/phrase saving confirmed separately (R19). A separable verb remains one
  lexical entry; independently savable larger expressions are separate cards.
- User requested compact principal-form notation instead of full grammar tables,
  followed by an explicit distinct-word generation/occurrence-linking pass
  separation. R03/R04/R26 and the design now reflect it. "Distinct word" uses
  lexical/grammatical identity, not raw spelling; senses and context links remain
  explicit. Actual extra irregular forms alongside warnings, and additional
  noun principal forms, are still pending. No speedup/full-book proof is claimed.
- User resolved all six questions from the conversation review: strict answer
  checking, noun article/gender, known-entry exclusion, contextual prompt clues,
  then-proposed table coverage, and corrections in editable text annotations.
  The later compact-grammar requirement supersedes that table coverage.
- Codex was selected for preparation and completed a private excerpt first.
  The separate whole-book pilot used one Codex goal with user-directed pauses
  and resumptions. The user authorized reader and trainer development in
  parallel with annotation. Real-book ingestion followed the full-book gate.
- Full draft: specs/2026-11-26-epub-vocabulary-reader-design.md. It marks
  remaining controller-proposed defaults explicitly. It covers
  preparation/index contracts, whole-book feasibility, validation limits,
  responsive input, selection/scheduling, CLI, persistence, and acceptance.
- User clarified R01 after the first draft: multilingual operation is a core
  requirement, not just a future German/Czech extension. Revised language
  configuration, generic practice directions/grammar, segmentation interface,
  and acceptance checks for an additional pair. No design approval yet.
- Independent builder check: fresh read-only child design_builder_check,
  requested gpt-6.1-sol / medium; returned "nothing important left". No runtime
  model/effort metadata or allowance delta was exposed beyond the requested
  routing. No implementation review or product verification is claimed.
  A focused follow-up by the same read-only reviewer after the language,
  noun-target, and editable-annotation corrections also returned "nothing
  important left". Documentation consistency/whitespace checks passed.
- User requested a full Astra/high audit. The read-only astra_design_audit
  dispatch requested gpt-6-astra/high and was accepted; runtime metadata/usage
  are not exposed. It found eight contract flaws plus storage/ledger issues.
  Its initial verdict supersedes any readiness inferred from builder checks:
  not ready for implementation planning until corrected. See
  reviews/2026-11-26-astra-design-audit.md for findings and correction status.
- A01-A10 now have concrete draft corrections: generation/progress identity and
  reconciliation, direction-safe prompts/masks, fused components, general
  multilingual spans, shared/concurrent schedule rules, active Known exclusion,
  complete chapter ownership/footnote study links, private mutable storage,
  and corrected review provenance. Their new policy defaults are proposed, not
  silently user-approved. Astra re-review confirmed A01-A10 resolved, then
  confirmed the final generic-target/gender-inventory clarification. Final
  verdict: no blocking design findings; ready for planning subject to overall
  user approval and the early whole-book feasibility gate.
- User authorized a private real-data LLM feasibility assessment with Astra/high.
  Source measurements, sampled analyses, and assessment results are confined to
  ignored private/. This ledger records only the privacy requirement/checkpoint,
  not private book content or derived measurements. Assessment is not proof of
  a completed whole-book annotation run. Detailed state is in the private
  feasibility work log.

## Evidence and next step

- Repository initially contained only untracked AGENTS.md; no commits or code.
- Files changed during brainstorming: this ledger, the design draft, the Astra
  review record, and .gitignore (excludes
  .superpowers/ companion sessions). Preview lives under the ignored
  .superpowers/brainstorm/10754-1795726623/content/reader-and-practice.html.
- Publisher source for R17:
  https://www.piper.de/buecher/myrk-isbn-978-3-492-60259-4-ebook
- T01 implemented and verified locally; the checkpoint records synthetic, Unicode and package verification. No third-party dependencies were installed.
- Preview checks: Node JavaScript syntax check and authenticated localhost
  HTTP fetch passed; user reviewed and accepted the layout.
- Plan: [implementation plan](plans/2026-11-27-epub-vocabulary-trainer.md).
  T01–T03 cover extraction, Codex package, validation and the one-job full-book
  gate. T04–T09 cover ingestion, reader and learner state. T10–T11 cover
  browser and native-platform acceptance.
- T02 passed local and portable package checks. T03 passed both validators and
  independent linguistic review on the same complete private response.
- The [goal checkpoint](goals/2026-11-27-epub-vocabulary-trainer.md) tracks the
  measured real-book runtime and the remaining browser and platform acceptance.
