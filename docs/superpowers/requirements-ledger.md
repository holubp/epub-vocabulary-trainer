# EPUB vocabulary reader: requirements ledger

Updated: 2026-11-26. Stage: design builder-reviewed; awaiting user approval.
Owner: controller. Product implementation has not started.

## Confirmed requirements

All items below are pending design, implementation, and verification.

| ID | Requirement |
| --- | --- |
| R01 | Multilingual browser-based EPUB reading and vocabulary practice with configurable source/base languages per book. German/Czech are pilot languages only; CLI, schemas, reader, and training must not restrict the application to that pair. Other pairs use the same core workflow. |
| R02 | Every word is clickable and supports contextual translation/explanation, including function words, phrases, and disconnected constructions such as German separable verbs; not merely highlighted sample vocabulary. Equivalent mouse/keyboard/touch lookup is required by R10. |
| R03 | Explain the grammatical form used in the sentence and provide conjugation/declension tables including irregular forms. |
| R04 | Store each distinct grammatical table once in the book index; occurrences reference shared tables. |
| R05 | Selecting the translation/explanation saves the vocabulary entry for training. |
| R06 | Per-chapter vocabulary selection works both by saving unfamiliar entries while reading and by reviewing chapter vocabulary and marking known entries. Practice supports a chapter or the whole book. |
| R07 | Random practice with a selected translation direction, initially CZ-DE or DE-CZ. |
| R08 | Adaptive practice reduces the frequency of reliably recalled entries. |
| R09 | Practice answers are typed; device speech-to-text can populate the same field. Targets are book vocabulary, rather than substitute synonyms. Verb answers can be infinitives. |
| R10 | Laptop, tablet, and phone support with mouse/touchpad, keyboard, and touch/gestures. |
| R11 | Local Python server; browser connects to localhost on the same device. |
| R12 | Support Android, Windows including Cygwin, and Linux. |
| R13 | Separate Python preparation tool produces a package for a user-chosen LLM, usable in a chat environment or Codex; include instructions, output specification/schema, and validation requirements. |
| R14 | Process the entire book in one go, rather than user-managed chapter batches. LLM tool execution and file generation in Codex or chat are allowed. Complete book preparation precedes offline reading/practice. |
| R15 | Python validates returned annotation/index data during ingestion. Server is launched from the command line with a particular EPUB and its index. |
| R16 | Every user-invokable Python tool provides short and long option forms, including help, verbose, and debug modes. |
| R17 | Target pilot scale: Myrk by Michael Peinkofer; publisher lists 496 pages. Actual EPUB/token counts and full-book processing feasibility remain unverified. |
| R18 | Vocabulary knowledge and practice history are scoped per book. |
| R19 | Individual words and whole phrases can be saved separately; either or both can be practised. |

## Proposals and unresolved decisions

- Selected approach: Python prepares structured chapters with stable text
  identifiers for our own browser reader. Preserve text, headings, emphasis,
  images, and chapter navigation; reader styling may differ from the publisher's
  layout. User's latest selection of option 2 supersedes the earlier option 1.
- Alternative considered: integrate an existing browser EPUB renderer for its
  presentation/navigation support, at the cost of more complex annotation and
  input integration. User chose direct control of text/annotation interaction.
- Exact anchoring and annotation format are undecided. The original EPUB and
  its separate validated index remain server inputs (R15).
- Proposed: distinguish unreviewed, known, and to-practise entries; user has
  confirmed both selection workflows, not the exact state semantics.
- Proposed: direction-specific adaptive progress; algorithm is undecided.
- Proposed: Python server stores progress/selections/results. Portability and
  cross-device transfer are undecided; knowledge/history are per book (R18).
- Pending: Android Python environment (Termux is a candidate), supported runtime
  versions, frontend approach, and reader navigation/display choices.
- Visual companion accepted. User approved the reader/trainer preview's layout
  and clarified every word must be clickable (R02). Preview only annotates
  selected sample words; full coverage is a product requirement. Exact answer
  checking/state defaults shown in the preview remain proposals, not separate
  user approvals. Preview is not product implementation.
- Word/phrase saving confirmed separately (R19). A separable verb remains one
  lexical entry; independently savable larger expressions are separate cards.
- Pending: exact answer checking rules (spelling, case, diacritics, errors),
  grammatical table coverage, and ambiguous practice prompts.
- Pending: actual large-book spike/validation; a model producing a complete,
  linguistically correct index in one job has not been demonstrated.
- Reader approach has been selected. Finish design discussion, write/review the
  design, then request design approval before implementation planning under the
  brainstorming skill.
- Full draft: specs/2026-11-26-epub-vocabulary-reader-design.md. It marks
  controller-proposed defaults explicitly; none is user-approved yet. It covers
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
  The later language-scope clarification received a controller consistency
  review; the original independent check preceded that clarification.

## Evidence and next step

- Repository initially contained only untracked AGENTS.md; no commits or code.
- Files changed during brainstorming: this ledger, the design draft, and .gitignore (excludes
  .superpowers/ companion sessions). Preview lives under the ignored
  .superpowers/brainstorm/10754-1795726623/content/reader-and-practice.html.
- Publisher source for R17:
  https://www.piper.de/buecher/myrk-isbn-978-3-492-60259-4-ebook
- No dependencies installed, product code written, or product checks run.
- Preview checks: Node JavaScript syntax check and authenticated localhost
  HTTP fetch passed; user reviewed and accepted the layout.
- Next: user reviews the design and explicitly proposed defaults. If approved,
  invoke superpowers:writing-plans before any product implementation. No
  product code or dependencies yet. Full-book LLM feasibility and native
  platform evidence remain pending implementation/acceptance work.
