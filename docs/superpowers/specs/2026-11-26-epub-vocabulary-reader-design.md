# Offline EPUB vocabulary reader and trainer

Date: 2026-11-26
Revised: 2026-11-27 for compact grammar, two-pass generation/linking, and Codex preparation.

Status: draft updated for compact grammar and two-pass generation; overall
approval pending. The preceding full-table baseline received Astra/high clearance.
The user requested the [implementation plan](../plans/2026-11-27-epub-vocabulary-trainer.md).
Implementation status and verification are tracked in the
[goal checkpoint](../goals/2026-11-27-epub-vocabulary-trainer.md). Requirement IDs
refer to `../requirements-ledger.md`.

Earlier builder checks reported no planning questions. The user's subsequent
Astra/high audit identified contract flaws that those checks missed. After
corrections and focused follow-ups, Astra confirmed no blocking design findings
remain. Its findings and correction/re-review evidence are recorded in
`../reviews/2026-11-26-astra-design-audit.md`. The user resolved the six questions
about grading, noun targets, known entries, contextual prompts, table scope,
and text-file corrections. The later compact-grammar/two-pass requirement below
supersedes the previous full-table scope. Overall design approval is still pending.

## Intent and success

Read a foreign-language book with immediate, contextual help and practise its
vocabulary without an internet connection. The pilot is German reading with
Czech explanations and translation in either practice direction. Preparation
uses a user-selected model in Codex with local file and tool support.
The reader does not select a model or require an LLM connection.

This is a multilingual application. German and Czech define the pilot and its
linguistic acceptance examples, not the set of languages the application allows.
Each prepared book has a configurable source language and base language.

The target is a full-length novel comparable to Michael Peinkofer's *Myrk*,
listed by its publisher at 496 pages. Page count is a scale reference, not an
observed word/token count. Full-book LLM processing has not been demonstrated.

A successful pilot includes a fully processed book, contextual lookup for every
word, correct treatment of phrases and separable verbs, shared compact grammar
entries, and persistent per-book vocabulary practice. Merely rendering an EPUB,
validating JSON, or demonstrating a handful of annotated words does not satisfy
the goal.

## Confirmed user decisions

- A local Python server serves a browser on the same device through localhost.
  Android, native Windows, Cygwin, and Linux are target environments. Laptop,
  tablet, and phone interaction includes pointer, keyboard, and touch/gestures.
- The server is launched with a particular original EPUB and its prepared index.
- A Python preparation tool packages book data, instructions, output
  specification/schema, and validation tools for the user’s chosen Codex model.
- Source and base languages are configurable per book. Preparation, ingestion,
  schemas, reader explanations, and practice work with that configured pair;
  they must not restrict language choices to German and Czech.
- Preparation covers the whole book in one go. The user does not coordinate
  chapter batches. Codex may execute local tools and generate data files.
- All chapters are prepared before offline use. Runtime reading, explanations,
  grammar, and practice use local data.
- Every word supports lookup, including function words. Explanations include
  contextual meaning, base-language translation, the form in its sentence,
  compact principal forms, article/gender where applicable, and irregularity
  warnings. Full conjugation/declension tables are no longer required.
- Phrases and disconnected constructions are explicit. `baut ... auf` is a
  use of `aufbauen`, rather than independent lookups for unrelated meanings.
- Generate shared lexical/compact-grammar entries once per distinct dictionary
  word, then link EPUB occurrences to those entries in another pass. Word and
  phrase saving are separate actions; either or both may be saved.
- Vocabulary is selected by saving unfamiliar entries while reading or by
  reviewing chapter vocabulary and marking known entries. Practice can use a
  chapter or the whole book, in either direction, in random or adaptive mode.
- Answers are typed, including through the device's speech-to-text. Practice
  targets the vocabulary from the book, rather than substitute synonyms. Verb
  practice accepts the infinitive.
- Answer checking is strict about spelling, capitalization, and diacritics,
  with the proposed whitespace/Unicode normalization accepted. Noun practice
  includes the appropriate article/gender rather than accepting a bare German
  noun without its required article.
- Entries manually marked known disappear from practice until explicitly
  selected for practice again. Contextual clues disambiguate practice prompts.
- Compact language-appropriate grammar replaces the previously accepted
  exhaustive German table coverage. Additional exceptional forms beyond the
  selected principal parts, versus warning-only irregularity notes, remain a
  detail to confirm; the representation supports either without full tables.
- Annotation corrections happen in editable text files followed by validation
  and reimport. An in-reader annotation editor is not required.
- Reliable recall makes an entry less frequent in adaptive practice. Knowledge
  and practice history stay per book.
- All user-invokable Python tools offer short and long option forms, including
  help, verbose, and debug.
- The reader/trainer mockup's overall layout was accepted. Its selected sample
  annotations are illustrative; full word coverage remains mandatory.

## Approaches and selection

1. **Existing browser EPUB renderer plus annotations.** A library such as
   EPUB.js supplies EPUB presentation and navigation. The application must map
   annotations and accessible interactions into the renderer's book documents.
   This favours publisher presentation and reuse of reading navigation.
2. **Python-prepared chapters and an application-owned browser reader.** Python
   extracts structure, produces stable word locations, and connects the browser
   directly to annotations. This favours predictable word/phrase interactions
   and responsive behaviour, while requiring our own reading navigation and
   definition of supported presentation features.

The user selected **approach 2**, correcting an earlier selection of 1, for the
reasons above. The original EPUB remains an input; preparation does not replace
its prose with LLM-generated prose. Preserve text, headings, emphasis, images,
and chapter navigation; publisher-specific styling may change.

## Proposed scope and builder choices for approval

These are design proposals made by the controller, not additional decisions
already made by the user. They become the implementation baseline only if the
user approves this document.

- One local learner per progress file; multiple browser tabs share that file.
  Annotations are read-only at runtime. There is no account system or automatic
  transfer between devices. Progress can be moved with a documented, closed-
  server file copy procedure.
- Android runs Python in Termux. Use Python 3.11 or later, ordinary browser
  JavaScript, CSS, and HTML. No Node/browser build tool is required to run the
  product. Latest runtime compatibility must be checked before choosing pins;
  this workspace currently has Python 3.14.6.
- The first supported books are reflowable EPUB 2/3 novels. Headings, paragraphs,
  lists, emphasis, raster illustrations, ordinary tables, internal navigation,
  and footnotes are in scope. Fixed-layout publications, executable book content,
  video/audio, and mathematical or interactive publications are outside the
  first release's presentation contract. Unsupported essential content receives
  a precise diagnostic rather than silent omission. The pilot book's actual
  compatibility must be inspected.
- The initial UI is English, with linguistic explanations and translations in
  the configured base language. Language choices use standard language tags,
  not a German/Czech enumeration. Schemas and compact grammar are language-neutral;
  language-specific features and principal-form inventories are data/profiles, not
  fixed German columns. Another source/base pair can use the same preparation,
  import, reading, and training workflow without changing the core application.
  German/Czech receives the pilot's detailed linguistic acceptance audit;
  successful operation with another pair does not imply its linguistic accuracy
  has received the same audit.
- Distinguish unreviewed, known, and to-practise entries. Track practice by entry
  and direction. Detailed behaviour is specified below.
- Audit-driven proposals are explicit below: retaining index generations,
  progress reconciliation/reset policy, separately savable fused components,
  and the exact retry/concurrency scheduling policy. They preserve the confirmed
  requirements but have not been individually chosen by the user.

## Components and stored artifacts

1. **CLI and extraction layer:** reads the EPUB, establishes book/chapter/text
   identity, and produces the LLM preparation package.
2. **Portable LLM task package:** full-book data, instructions, schemas, examples,
   and a standalone Python validation runner. No API key or automatic provider
   integration is required.
3. **Validation and ingestion:** checks the LLM response against the EPUB and
   compiles it into a local annotation database transactionally.
4. **Local Python application:** serves chapter content, annotation queries,
   vocabulary selection, practice, and progress persistence.
5. **Browser UI:** reading, vocabulary review, and typed practice. It loads only
   local assets and never asks an LLM for a missing explanation.

Three file groups have separate roles:

- `book.epub`: original source, unchanged.
- `book.index.sqlite3`: compiled annotation index with shared lexical data,
  grammar, occurrence mappings, identity, and format/version metadata.
- `book.progress.sqlite3`: mutable reading position, selection states, practice
  events, and scheduling state for this book.

The authoritative editable annotations are UTF-8 JSON/JSON Lines text files in
a versioned directory structure. A ZIP of those same files is the transport
format for exchanging results with an LLM. Validate and ingest accept either
the extracted directory or the ZIP, under the same format and validation rules.
The compiled SQLite database is for runtime use, not something the LLM must
construct. SQLite provides indexed lookups without loading every occurrence
and every grammar entry into browser memory. The server queries one chapter/entry at
a time. The browser does not download the entire novel's annotation database.

### Private real-data evaluation

User-supplied private test books and every source-derived artifact belong under
the root `private/` directory, which Git must ignore. Never stage, commit, force-
add, or publish that directory or copy its content, annotations, measurements,
or assessment reports into GitHub-bound files. Keep detailed feasibility and
linguistic evidence there; public design/status records contain only generic
workflow/privacy statements. Verify ignore coverage and absence from tracked
files/history before handling a new private fixture and before any commit.

### Study identity, index generations, and corrections

Keep source identity, entry identity, and learning content separate:

- Source identity is the original EPUB hash plus extraction-contract version.
- A study namespace adds annotation lineage and the configured source/base
  language pair. Changing either language never reuses another pair's progress.
- Stable entry IDs identify a sense or phrase within that lineage. Dictionary
  spelling, glosses, and numeric record positions are not identity algorithms.
  IDs are retained across corrections; sense splits/merges are explicit changes.
- Each direction has a learning-content fingerprint over its sense definition,
  prompt meaning, accepted answer(s), article/gender response contract, and
  normalization policy. An answer or meaning change must change the fingerprint.
  A separate prompt revision identifies the exact cue/context/mask presentation.
  Explanation prose and grammar-card formatting alone do not change learning content.
- An index generation is an immutable, content-addressed compilation of one
  complete annotation revision, including these identity/fingerprint records.

Ingest does not know all progress databases a user might later supply with `-u`
and must not claim to migrate them. It validates annotations and produces an
index generation. Before replacing a named index path, all servers using that
path/generation must be stopped; cross-process coordination enforces this.
Explicit replacement retains the previous generation under its printed revision
path before promoting the new one. Failure leaves the previous generation
usable. Reimport never overwrites or deletes a progress database.

Every `serve` invocation checks its actual progress file against the generation,
including files outside the default location. If namespace, entry identities,
and learning fingerprints agree, prior progress remains usable. Compatible
presentation-only changes may update the index binding without altering recall
history. Otherwise startup produces a compatibility report and does not open a
practice session against mismatched progress. It prints the retained old index
path so the old working combination can still be used.

**Proposed resolution policy:** a `reconcile` command takes the old index, new
index, and actual progress file, and writes a new progress file. Inputs remain
unchanged and all affected servers must be stopped. A preview report is the
default; writing requires an explicit output path and acceptance of its reported
learning resets. For unchanged identities with changed learning content, retain
selection state and immutable history but reset the affected direction's streak
and due state. Known entries remain Known and excluded. Preserve unaffected
schedules. Historical answers retain their original fingerprint and are never
rewritten to look as if they answered the corrected content.

Identity changes require an explicit text mapping: old/new IDs, split/merge
relationships, and a user-chosen selection state for each resulting entry.
Reset schedules for identity-changed entries; retain historical events under
their old IDs with the mapping as provenance. No semantic match, Known-state
inheritance for a split, or mastery transfer is guessed. A different language
pair or source/extraction identity requires a new study namespace/progress file,
not cross-language/source migration. A lineage change requires explicit mapping
for every carried entry; equal-looking IDs in unrelated lineages are not matches.
Without a valid mapping/acceptance, retain the old usable combination; the user
can explicitly start a fresh progress file instead. This correction policy is
a controller proposal for overall approval, not a previously approved reset rule.

## EPUB extraction and stable locations

Read package metadata, spine, EPUB 3 navigation or EPUB 2 NCX, content documents,
and required local resources. Preserve the navigation tree separately from a
complete, nonoverlapping partition used for chapter ownership:

1. Establish primary reading order from spine documents marked as linear.
   Resolve valid navigation targets to exact source positions, sort by reading
   order, and collapse duplicate targets without discarding their UI labels.
2. Each distinct navigable start introduces a chapter range ending at the next
   start. Text before the first target gets a front-matter range. A parent
   introduction before its first child gets its own labelled range; nested
   navigation must not duplicate the child's source text into a parent range.
3. If no usable navigation exists, use reading-order document ranges and report
   generated labels. Empty/invalid targets produce diagnostics, not text loss.
4. Auxiliary spine documents and readable manifest documents outside the primary
   sequence appear in supplementary ranges. This includes separately stored
   footnotes. Navigation-only documents are navigation, not duplicated prose.
   Every included text block, including otherwise unreferenced readable content,
   has exactly one owning range; required unsupported content is diagnosed.

Thus every included source position has one owner, without gaps or overlapping
ownership. Each footnote/reference can additionally associate its supplementary
text with the chapter(s) linking to it for study. This association is not a
second copy of the source: chapter vocabulary includes referenced note entries,
and whole-book practice deduplicates the union by entry ID. A supplementary
range remains directly navigable, with backlinks and reading-position return.

Use the same versioned extraction code for preparation, ingestion, and serving.
The preparation manifest contains the EPUB's SHA-256, extraction and segmentation
contract versions, source/base languages, ordered canonical blocks/hashes,
chapter ranges, and exact text lengths. It does not freeze a whitespace-derived
lexical-word inventory. Serving a mismatched EPUB/index fails before the reader
opens. A changed EPUB is a different source even if the title is identical.

Assign source document/block identifiers deterministically. Surface units are
identified by validated block/range anchors from the response segmentation.
Offsets are half-open Python Unicode code-point ranges over canonical text.
The server emits the accepted unit IDs into HTML; browser UTF-16 offsets do not
become a second source-location system.

Extract logical words across inline markup. For example, emphasis inside a word
must not create two vocabulary entries. Preserve a mapping back to each original
text-node segment so all segments select the same token. Specify whitespace,
entity decoding, soft-hyphen, apostrophe, and internal-hyphen rules in the
versioned format and test them. Use NFC for canonical linguistic comparisons,
with mapping to original displayed text; do not silently rewrite the prose.

### General multilingual segmentation path

The LLM task supplies segmentation as declarative source spans for every block,
including languages without spaces and mixed-language passages. The ordered
surface-unit ranges partition the canonical block exactly into lexical units,
punctuation/symbols, and whitespace. Endpoints must respect grapheme boundaries;
classifications cannot hide letters/numbers as punctuation or discard content.
Whitespace/punctuation is not an independent practice word. Every lexical unit,
including function words and proper names, has coverage as described below.

Optional language profiles supply versioned segmentation suggestions, compact
grammatical feature/form inventories, and article/gender response conventions. Preparation
selects the most specific configured language-tag profile or the general
span-based path, records the choice/version, and packages it. Missing a built-in
profile does not reject a language or force space/per-character word boundaries.
The LLM supplies that language's segmentation and nonexecutable grammatical
inventory in the general path, validated under the application's trusted generic
schema. German's selected compact inventory is the pilot profile. Profiles
and inventories are data, never supplied Python or replacement JSON schemas.

Language tags can be attached to surface units/components for code switching.
Exact source matching and coverage are deterministic checks; the linguistic
correctness of word boundaries and grammar inventories needs linguistic review.
Do not claim that Unicode default boundaries prove correct word segmentation
for every language. Require a real no-space-language segmentation/lookup fixture,
not only Unicode storage tests. Unicode scripts, combining marks, and text
direction must round-trip without core-language allowlists.

Render a safe structured subset of the source with local image/resource
references and application styling. Preserve supported text and structure.
HTML cleaning and surface-unit wrapping must not corrupt emphasis, links,
footnotes, or source ranges. Accepted segmentation is used for hit testing;
rendered prose must exactly agree with the canonical extraction/source mapping.
Local chapter rendering is deterministic, not LLM-generated replacement prose.

## Linguistic model and sharing

The interchange specification separates the following record types. Exact
field spelling and SQL indexes are left to implementation planning, but these
relationships and invariants are the contract.

| Record | Meaning and required relationships |
| --- | --- |
| Lexeme | Language, dictionary form, part of speech, gender/other lexical properties where applicable, and shared compact-grammar reference. Homographs with different grammatical identities stay distinct. |
| Sense | A particular contextual meaning of a lexeme, base-language gloss/translation, stable per-book sense key, and canonical practice targets. Several occurrences can share a sense. |
| Compact grammar | One structured set of language-labelled principal forms, article/gender, irregularity warnings and relevant lexical properties. Several senses/occurrences reference the same record. It is not an exhaustive paradigm. |
| Surface unit | A validated source block/range, exact surface text, lexical/punctuation/whitespace classification, and language where needed. It is a source/hit-test unit, not necessarily one lexeme. |
| Coverage group | One or more exact ordered lexical surface-unit IDs, with one or more component analyses. Each lexical surface unit belongs to exactly one group. |
| Component analysis | A lexical interpretation within a coverage group: stable component ID, lexeme/sense references, grammatical features, contextual explanation, and surface roles. Subranges are used only when linguistically/source-valid; fused components can share the full surface without fictitious substrings. |
| Phrase | Dictionary form of an expression, sense/translation and practice target, and lexical components where useful. It is independently savable. |
| Phrase occurrence | Exact ordered source references and component-analysis references for that expression. Components can be nonadjacent and overlap other phrase annotations. |
| Practice bundle | An entry/direction's response contract, canonical answer data, learner-visible prompt/cue data, context reference, explicit mask ranges, disambiguation information, and learning/prompt fingerprints. Answer and pre-answer display fields are separate. |

Every lexical surface unit belongs to exactly one coverage group, and every
group has complete component analyses. Most groups have one surface and one
component. `baut ... auf` has two nonadjacent surfaces and one component for
`aufbauen`, with finite-verb and separable-particle roles. Selecting either
surface opens that verb's contextual explanation and highlights both. The
particle is not an unrelated preposition card.

The reverse relationship is also valid: a fused surface such as German `zum`
expresses components of `zu` and an inflected article. One group owns the surface
and supplies both component analyses/shared-grammar references. Exact orthographic
substrings are not invented for components that cannot be separated that way.
French contractions and clitic-bearing forms use the same representation.
Selecting the surface shows the combined explanation and identifiable components.
**Proposed save behaviour:** each meaningful lexical component can be saved
separately; a contraction as a whole is a separate card only if an explicit
word/phrase entry defines its learning target. This extends the existing
separate-save interaction; it is not permission to replace targets with synonyms.

Larger idioms can include that verb and other words. Secondary phrase memberships
may overlap groups. The explanation exposes the relevant components/lexemes and
each phrase as separate sections with separate save
actions. Saving one does not save the others, and knowing a word does not mark
an entire phrase known. Repeated saves are idempotent.

A word with different meanings has different sense entries. Repeated use of
one meaning has one card in the book's language-pair/lineage namespace, with
references to its owning/study-associated chapters and example passages. A
chapter list includes it through either an owned occurrence or an explicit
footnote study association, without duplicating knowledge/history.

Store compact grammar once per lexical/grammatical identity. Inflected spellings
and repeated occurrences reference it; a spelling change does not create a new
dictionary word. Meanings are separate sense records and can share grammar.
Homographs with incompatible grammatical identities remain separate entries.
Ingestion rejects conflicting definitions and interns exact duplicate shared
records. Use structured labelled forms/features, not LLM-supplied HTML or an
opaque abbreviation string that validation cannot interpret.

### Compact grammar scope

Use the customary principal parts appropriate to the language instead of full
conjugation/declension grids. Verb entries include the dictionary form, selected
present/first-person form where applicable, past and participle forms, auxiliary,
separability/reflexivity, and irregularity warnings. Nouns include article/gender
where applicable and irregularity warnings. Other word classes retain concise
language-appropriate properties and warnings without exhaustive inflection cells.

Exact additional form choices are pending: in particular, present stem changes
not exposed by a first-person form, noun plurals/exceptional case forms, and
whether a warning must include those actual forms. This is not authorization to
guess regularity, invent missing forms, or impose European categories on all
languages. The selected compact inventory must be explicit before its validator
or feasibility slice is treated as complete.

The sentence's actual grammatical form is still explained. A reduced shared
grammar card does not remove occurrence-level analysis or phrase recognition.

### Two-pass generation and linking

Both passes run within the one user-started whole-book preparation job:

1. **Shared lexicon:** discover the book's dictionary words from its forms and
   contexts, including separable constructions. Create each language/lemma/
   grammatical-identity entry and its compact grammar once. Record book-relevant
   senses and expression entries with stable IDs; do not generate one grammar
   card for every spelling or occurrence.
2. **Contextual linking:** segment/map the complete source and select the correct
   lexical/sense IDs for each occurrence. Store source references, grammatical
   features, component roles, and phrase links; keep compact grammar in the
   shared records. Reuse an identical form-analysis explanation by reference
   where valid, while retaining context-specific choices and notes.

The linking pass needs linguistic context, not merely spelling matching. It
connects `baut ... auf` to `aufbauen`, and distinguishes a particle/preposition,
homograph, or different sense as required by the passage. Dictionary discovery
itself can inspect those passages; the passes are not assumed to be independent.
If linking reveals a missing word/sense/expression or a mistaken shared entry,
repair/extend the same registry and affected links, rather than fabricate a
match or duplicate grammar. Final reconciliation checks all links and uniqueness.
"Once per word" means shared generation/storage, not a ban on correcting an
entry. No user-managed chapter jobs or runtime LLM calls are introduced.

## Whole-book preparation contract

One preparation invocation produces a single package for the complete book.
One user-started Codex job consumes it and returns a complete response package.
The LLM may inspect files in sections, run Python, generate data files, and
repair validation errors inside that task. This does not require the user to
coordinate chapter exchanges or accept a partial book. It also does not mean
the entire expanded index must be printed in one text response.

The preparation package contains:

- A top-level task instruction with source/base language, whole-book completion
  requirements, available files, and precise run/return commands.
- The immutable source manifest and complete canonical block text/ranges, with
  chapter ownership, language/profile metadata, and sufficient context for
  linguistic work. Candidate segmentation can be included as suggestions;
  the general path can refine it against immutable source coordinates.
- Human-readable format specification, versioned JSON Schema Draft 7 files,
  expected file inventory, and small valid/invalid examples, including a
  separable verb, a fused contraction, a no-space-language passage, an idiom,
  an irregular form, and direction-specific practice cues/masks.
- A standalone validation command with its project-generated schema validators
  and semantic checks, executable using standard Python in the LLM environment.
  It takes the returned package and preparation manifest as explicit inputs.
- Output templates and a completion checklist that requires successful
  full-inventory validation and counts for all chapters, not an LLM assertion
  that the book is complete.

The response contains a manifest plus JSON/JSON Lines for surface segmentation,
coverage groups/component analyses, lexemes, senses, compact grammar, phrases/phrase
occurrences, practice bundles, and nonexecutable language inventories. Large
record streams use JSON Lines for bounded-memory validation. The manifest binds
the result to the source hash/extraction version and records counts, language
pair, annotation lineage, format version, and preparation provenance. The initial
package establishes lineage, retained in corrections. A new unrelated preparation
has a new lineage unless an explicitly supplied prior annotation set establishes
continuity; there is no automatic cross-run sense matching. Provenance may name
the user-chosen Codex model/settings without embedding credentials.

Corrections do not require editing SQLite or repeating whole-book LLM analysis.
The user extracts the response if necessary, edits its text annotation records,
then validates and ingests that directory to rebuild the compiled index.
Keep source document/block IDs and source identity intact. Segmentation changes
must still match exact source ranges; their derived surface IDs may change.
Validation derives/checks record counts, learning fingerprints, and changed
entry identities. Index generation and progress reconciliation follow the
separate contracts above, including for a nondefault progress file.
Document this workflow with an example translation or grammatical-form fix.
The text files remain authoritative after successful ingestion.

Instructions require contextually chosen senses and detection of expressions
and split constructions. Bulk filling every word with a generic dictionary
translation, placeholder grammar, or an unanalysed status does not meet the
task. Tools can perform deterministic extraction and data assembly; the task
still requires linguistic analysis. The model must not replace book text,
invent document/block locations, ignore function words, use an unrelated schema
as its authority, or finish after selected chapters.

Prepare reports actual content size, code-point/block/chapter counts, and
estimated artifact overhead. Pre-analysis lexical word counts are labelled
estimates; exact accepted surface/component counts are reported after validation.
An exact provider context/output estimate is
reported only if that provider's tokenizer/limits are supplied and verified;
otherwise it is labelled unknown. There is no promised universal model
compatibility or automatic switch to another provider/account/API.

Feasibility at the pilot scale is an early implementation gate, before building
the full reader/training feature set. First establish the minimal preparation,
interchange, and validator path needed for an actual novel-sized one-job trial.
Tool-written
files remove the need to print all output in chat, but do not establish that a
chosen LLM can analyse a full novel accurately in one job. Test that workflow
with a suitable actual novel before committing to the remaining implementation,
and retain it as final pilot acceptance evidence. If the chosen
environment cannot finish it, retain the diagnostic evidence and report the
blocker; do not silently substitute a chapter workflow.

## Validation and ingestion

Validation is the same contract locally and in the LLM package. The product
ships the format specification/schemas and generates standalone structural
validators from its trusted schemas as build artifacts, with equivalence tests
against the source validator. LLM-supplied schemas or executable Python are
never loaded as validation authority.

Validation covers, in order:

1. ZIP/directory integrity, bounded file/record sizes, allowed members, duplicate
   paths/JSON keys, encoding, and supported format version. Reject path escape,
   symlinks, corrupt/truncated records, and nonfinite JSON values.
2. Strict record schemas: types, required fields, enums, nonempty content, ID
   uniqueness, and absence of unexpected fields. Disable schema default
   insertion; incomplete records must not be repaired by invented defaults.
3. Source identity, language pair/lineage and contract versions, full canonical
   block inventory, and exact surface/range matches against fresh extraction.
   Surface segmentation partitions every block without overlaps/gaps or hidden
   lexical content; chapter ownership partitions included source content too.
4. Referential integrity and semantic structure: all referenced entries/grammar
   exist, each lexical surface unit belongs to one coverage group with complete
   component analyses, and fused/disconnected relationships refer only to valid
   source anchors. Required compact fields/forms follow the applicable pilot
   profile or the generic-schema-validated language inventory; unavailable forms
   require applicable reasons. No exhaustive tense/case-cell grids are required.
   A supplied inventory is not proof of linguistic
   completeness for an unaudited language.
5. Chapter/entry memberships, book-wide deduplication, stored practice targets,
   and completion counts derived from records rather than trusted manifests.
   Ensure a practice target belongs to its actual book entry; additional
   synonym targets are not automatically accepted. Validate both direction
   bundles, their context/mask references and visible-prompt collision rules;
   recompute learning/prompt fingerprints rather than trust supplied hashes.

Errors identify file, record/JSON path, source chapter/token when available,
and expected versus actual values. Directory and ZIP inputs are snapshotted for
validation/compilation; changed inputs cannot promote a mixture of revisions.
Return a nonzero status and optional report.
No incomplete or invalid book is made available for normal reading.

Structural and source validation cannot prove that every translation, grammar
analysis, segmentation, prompt disambiguation, or phrase detection is
linguistically correct. Separate linguistic
fixtures and a recorded pilot audit establish that evidence; do not label
schema validation as language correctness. Explicit placeholders and missing
analyses fail validation, while subtle linguistic errors need linguistic review.

Ingest validates everything before promoting an index generation. Build into a
temporary file on the destination filesystem, enforce database foreign keys and
content invariants, close/sync it, then publish atomically. Existing output
replacement requires an explicit option, stopped-server coordination, and a
retained previous generation. Failure leaves old files usable. The original EPUB
and every progress file remain untouched. The completion report states which
generation was created and that existing progress is checked/reconciled on use;
it must not claim compatibility with unseen `-u` files.

Serve checks index integrity, source identity, and actual progress compatibility
before accepting a browser session, then pins that immutable index generation
for its lifetime. It does not execute database extensions, HTML,
schemas, or code supplied by the annotation package. A missing record at runtime
is an actionable index error, with no fabricated translation or network lookup.

## Reader and input behaviour

The accepted mockup establishes three primary views: Read, Vocabulary, Practice.
The reader has chapter selection, readable reflowing text, font-size controls,
and an explanation area. Reading position is stored by stable source location
with a relative within-block offset. Returning from practice, resizing, and
changing font size restore the same passage as closely as layout allows.

Every word is interactive; permanent dotted underlining of every word is not
required. Keep normal prose readable. Pointer hover/focus styling and explicit
selection make the available action visible without colouring the entire book.

- Pointer: hover displays contextual help in the adjacent panel; select a word
  to keep that explanation open while moving to its controls. Clicking its
  translation saves the word's sense. Phrase sections have their own actions.
  Hovering another word must not replace a pinned explanation while the user
  is interacting with its save/grammar controls.
- Touch: tap a word to open the bottom panel, tap the relevant translation to
  save, and use the close control or outside tap to return to reading. The
  panel scrolls for long explanations/compact grammar without moving the passage.
- Keyboard: the reader is a manageable Tab stop, not thousands of separate
  mandatory stops. Enter activates word navigation; arrow keys move between
  words; Enter opens the explanation. Tab reaches its word/phrase save actions
  and grammar controls. Escape closes and restores the originating word focus.
  Ordinary scrolling and input editing keep their normal key behaviour outside
  word navigation. Provide visible instructions and accessible labels.
- Preserve native text selection, long-press, scrolling, and pinch zoom. A
  horizontal swipe over the passage can change chapters only when it is clearly
  horizontal and not a selection, control interaction, or embedded-content scroll. Buttons
  provide the equivalent action. Gesture thresholds are left to the builder.

The desktop explanation is an adjacent panel. At narrow widths it becomes a
bottom panel with an accessible dialog/focus policy, a visible close action,
and a bounded height. Use capability checks as well as width: touch tablets,
hybrid laptops, and external keyboards must remain usable. A pointer-enabled
small screen must still be able to click rather than depending on hover.

An entry shows contextual translation, dictionary form, source form, grammatical
explanation, connected components/phrase meanings, source sentence, and compact
grammar sections. Explain that shared principal forms/properties belong to the
shared entry while this sentence has its own analysis. Phrase and word saves
have separate visible saved states. All actions work with keyboard and touch.

Internal book links/footnotes are navigable without losing position. On a word
inside a link, provide both lookup and following the reference as separate
accessible actions. Enlarged text and the on-screen keyboard must not conceal
practice controls. Use visible focus, sufficient contrast, labelled controls,
and touch targets of at least 44 CSS pixels for application controls.

## Vocabulary selection and knowledge state

Each per-book sense or phrase has one selection state:

- **Unreviewed:** not assessed or explicitly saved.
- **To practise:** selected from a reader explanation or vocabulary list.
- **Known:** explicitly marked as known from the list or explanation.

The chapter vocabulary view lists distinct senses/phrases actually occurring
there, including unreviewed entries. Users can mark known entries or select
ones to practise. Whole-book view is the union of those entries. Marking one
meaning does not alter another meaning or a phrase containing it.

Practice has explicit scope, direction, mode, and pool controls:

- Scope: a selected chapter or whole book.
- Pool: saved for practice, or all entries not marked known. The latter supports
  practising directly after marking familiar chapter vocabulary, without a
  second manual save pass. Unreviewed entries keep that label until assessed.
- Direction: source-to-base or base-to-source (DE-CZ or CZ-DE in the pilot).
- Mode: random or adaptive.

Known entries are excluded from both pools until explicitly selected again.
Recheck eligibility when issuing a card and when accepting its answer. Marking
Known increments an explicit-selection revision and invalidates queued/displayed
cards for that entry in every session/direction. A stale submission is retained
only as cancelled evidence, gives no success/failure or scheduling change, and
the UI moves to another eligible card. Answering never reverses a Known choice.

An accepted first attempt on an Unreviewed entry changes it to To practise in
the same transaction, only if no intervening explicit selection occurred. That
automatic transition is distinguished from an explicit-selection revision.
If an answer commits before a Known action, the later action wins; if Known
commits first, the answer is cancelled. Successful practice never silently marks
Known. Reliably learned To-practise entries remain eligible for occasional
adaptive review. Repeated explicit save/mark requests are idempotent.

Selection state is shared across chapters of this book; chapter filtering
changes which entries appear, not the identity of the entry. Direction-specific
recall history remains separate. New books begin independently.

## Typed answers, feedback, and scheduling

Each card specifies the target language and a language-appropriate canonical
response contract for its original book word/phrase sense. Adjectives, adverbs,
articles, pronouns, conjunctions, and other parts of speech use their stored
dictionary/lexical targets. Verb infinitives, noun article/gender, and complete
phrases are specializations of that general contract, not an exhaustive list
of trainable categories. A stored verb infinitive is accepted where the language
has one; otherwise use its appropriate canonical verb form without inventing
an infinitive. Inflected production is not a hidden conjugation test.

Accepted checking rule: normalize NFC, trim outer whitespace, and collapse
repeated internal whitespace. Preserve case, accents, umlauts, and the distinction
between German sharp s and `ss`. Store the exact accepted target and explicitly
defined orthographic variants; a meaning-equivalent synonym is not a variant.
Noun practice includes article/gender according to the target language. German
noun production requires the correctly gendered article plus dictionary noun,
for example `der Wald`; a bare `Wald` is incomplete. A wrong or missing required
article is incorrect. Where the language has grammatical gender but no articles,
the validated profile or general-path language inventory supplies an explicit
labelled gender response alongside the typed noun. Those same conventions cover
articles that do not uniquely express the required gender. Languages without
grammatical gender do not invent one.
Prompts, stored answer targets, feedback, and scheduling cover the whole noun
answer; feedback shows the dictionary form and relevant article/gender.

### Direction-specific prompts and disambiguation

Labels, response conventions, and answer-field language metadata come from the
configured pair; DE-CZ/CZ-DE are pilot examples, not fixed modes. Each entry has
separate direction bundles with response/answer data kept apart from pre-answer
display data. The server sends learner-visible fields only until submission or
explicit reveal; it never includes a hidden answer as a tooltip/grammar section.

- **Source-to-base:** show the book's source word/phrase and its source-language
  passage. A source-language sense cue may clarify ambiguity. Do not show its
  base-language gloss, translation, or target gender before the answer. The
  expected response is the stored base-language target with required gender
  information. An unmasked source word is intentional recognition input.
- **Base-to-source:** show the canonical base-language translation and a
  base-language distinguishing cue. An optional source cloze provides context.
  Its explicit mask spans cover all target source components, including split
  particles and required articles even when adjectives intervene. A component
  inside a fused surface masks the whole relevant surface if it has no valid
  independent substring. Do not expose the target lemma, its gender labels,
  or a second unmasked occurrence in the displayed context.

Context references and mask spans are part of the stored practice bundle, not
inferred later from an adjacent noun token or substring replacement. Bundles
reference the relevant component/phrase occurrence and article components
explicitly, so lexical decomposition and masking agree. A different context can
be selected only with its own validated mask/visibility information.

Preparation must provide distinguishing cues for targets sharing a translation.
Different expected answers may not have identical learner-visible prompt
signatures after masking; reject such collisions until corrected. A chapter
label alone is not a semantic distinction. Linguistic review also checks cues
that differ textually yet leave interchangeable source words unresolved; expand
context or provide a meaningful cue while retaining the exact book target.
Known unresolved ambiguities are validation/review failures, not permission to
accept synonyms, count an arbitrary response wrong, or silently omit the card.
Structural collision/masking checks do not prove all semantic ambiguity absent.

Check locally on submit. A wrong answer shows the expected target and retains
the incorrect result; revealing/skipping is not a successful recall. A card
captures namespace, entry/direction, learning fingerprint, prompt revision,
explicit-selection revision, and per-entry/direction result revision. The first
submission is accepted only if these still match current state. Otherwise it
is cancelled, not scored as wrong. Duplicate requests return the same outcome.
Distinct concurrent attempts against one revision cannot both advance learning:
acceptance and result-revision increment occur in one serialized transaction.
Different directions have separate result revisions. Speech-to-text writes
ordinary text into this same checked input.

Random mode shuffles eligible entries without replacement in a round, then
starts another shuffled round. Recheck current selection before issuing each
queued card. Accepted random results use the same scheduling transition as
adaptive results; rapid repeats cannot manufacture a successful review streak.

Proposed initial adaptive algorithm is intentionally explicit and testable:

- State per entry/direction includes learning fingerprint, successful streak,
  last result, next due time, result revision, and any pending error-retry state.
  Immutable events record attempt origin, target revision, and accepted/cancelled
  status. A cancelled/stale attempt never changes the schedule.
- Correct streak intervals: 10 minutes, 1 day, 3 days, 7 days, 14 days, then 30
  days; further consecutive successes keep the 30-day interval.
- One shared transition applies in every mode. On accepted submission, a correct
  answer advances the streak and sets its interval only if the entry is new for
  this learning revision, is due at submission time, or has an authorized
  within-session error retry. An early correct random/extra answer records recall
  but leaves streak/due time unchanged. All accepted results increment the result
  revision even when the interval does not change.
- Any accepted incorrect/revealed/skipped answer resets streak to zero and due
  time to two minutes later. It also opens a within-session retry ticket. The
  ticket is bound to its session/direction and result revision. It can authorize
  one early retry after accepted completion of cards for
  up to two distinct other eligible entries (two when available, one in a
  two-entry pool). With no other entry, wait until due or explicitly choose
  extra practice; there is no automatic immediate loop. Cancelled cards do not
  count as intervening completions. Any accepted result closes the old ticket;
  an unsuccessful one creates a new ticket. Cancellation changes no ticket.
  Consuming/replacing a retry ticket is atomic.
- Adaptive selection considers due reviews and authorized error retries as the
  review pool, and never-reviewed entries as a separate new pool. When both
  exist, interleave at most two review cards before one new card; use ascending
  due time with shuffled ties among reviews and shuffled new entries. This
  prevents a whole book of new entries from starving retries, or vice versa.
  Avoid an immediate repeat while another eligible entry exists.
- Only when no due review, authorized retry, or new entry is available, show
  the next due time and offer explicit extra practice. Extra practice uses
  positive inverse-interval weights over eligible entries, so reliable words
  appear less often. It follows the same shared result transition, including
  early-success protection. An empty pool offers vocabulary selection; a
  single-entry pool never waits for nonexistent intervening cards.
- Use an injectable clock/random source in tests and UTC timestamps in storage.
  Never claim a cognitive/scientific efficacy beyond the observed behaviour.

This is a controller proposal, not a user-selected scheduling algorithm. The
builder can change internal representation but cannot remove random mode,
direction selection, typed answers, or the decreasing frequency requirement.

## Persistence and local server

Use separate read-only annotation and mutable progress databases. Progress
includes source/namespace identities, stable entry keys, learning fingerprints,
knowledge and explicit-selection revisions, source reading location, attempt
IDs/revisions, immutable results, and direction-specific schedules. Validate
foreign keys and revisions within each state-changing transaction. Duplicate
requests are idempotent; stale distinct attempts cannot advance the same result
revision twice. Current selection is authoritative even in active sessions.

Default mutable progress to a platform application-data directory, not beside
an EPUB/index that may be on Android shared storage. Use a stable per-source,
language-pair, and lineage path; print the actual path at startup. Android/Termux
uses its private application filesystem; Linux/Cygwin use the user's application
data directory; native Windows uses local application data. `-u` can select
another location with verified locking/durability support. Diagnose unsupported
locations and explain how to use a supported one rather than assuming a journal
setting repairs filesystem locking. Portability tests must record the actual
filesystem, locking/concurrency behaviour, and journal mode. No shared-storage
support is claimed without that evidence. Immutable source/index files can stay
in the user's book location under the index-generation contract.

One server process owns a given progress file at a time; multiple tabs use that
process. Reconcile/backup/index replacement requires affected servers stopped
and cross-process coordination, not a stale-PID assumption. Document a clean
closed-server backup/copy of the progress file and retained index generation.

The server binds to a loopback address and prints the full local browser URL.
One process opens one book/index pair. Another book can be opened by another
invocation on another port, with separate per-book state. Port conflicts produce
an actionable error. Shutdown closes transactions/databases cleanly.

Serve only application routes and manifest-approved book resources. Never use
an unrestricted directory listing/file server. Enforce allowed Host/Origin and
same-origin state-changing requests. Treat EPUB/index text as untrusted data:
strip executable markup, event attributes, forms, remote resource loads, and
unsafe URLs; escape explanations rather than rendering them as HTML. Do not
load remote fonts, scripts, schemas, or analytics. This preserves offline use
and prevents book markup from executing against the local progress API.

These controls apply in debug mode as well. The local tool is not a public
hosting service; LAN exposure and authentication are outside this localhost
design. No product deployment or publication is requested.

## Python commands and diagnostics

Proposed public entry point: `python -m epub_vocab`, with `prepare`, `validate`,
`ingest`, `reconcile`, and `serve` subcommands. This is a naming proposal; it
implements the
separate user-facing tasks without requiring platform-specific launch scripts.
Every public option, including any added later, has a short and long form.
Common options work at the root and subcommand level.

| Option | Purpose |
| --- | --- |
| `-h`, `--help` | Contextual usage and examples. |
| `-V`, `--version` | Product and format version. |
| `-v`, `--verbose` | Flush phase starts, counts, elapsed times and periodic updates to stderr. |
| `-d`, `--debug` | Include verbose output, subphases, batched index row counts, sanitized request timing, and technical error diagnostics. |
| `-b`, `--book` | Input original EPUB. |
| `-s`, `--source-language` | Preparation source language; use EPUB metadata when unambiguous, otherwise require a value. |
| `-t`, `--base-language` | Preparation base language, such as `cs`. |
| `-o`, `--output` | Preparation ZIP, ingestion index, optional validation report, or new reconciled progress file according to command. |
| `-r`, `--response` | Returned LLM response ZIP or editable directory for validation/ingestion. |
| `-i`, `--index` | Compiled index for validation/serving, or old generation for reconciliation. |
| `-n`, `--new-index` | New generation to reconcile against. |
| `-u`, `--user-data` | Actual progress database; serve defaults to a namespace-specific application-data path. |
| `-m`, `--mapping` | Optional explicit UTF-8 identity-change mapping for reconciliation. |
| `-a`, `--accept-learning-resets` | Acknowledge the reported reconciliation resets when writing a new progress file. |
| `-p`, `--port` | Local server port. |
| `-f`, `--force` | Explicit replacement of an existing generated output, where supported; never a blanket deletion. |
| `-F`, `--full-verify` | Run fresh index verification when `serve` opens each book. |

Library discovery, listener readiness, and the first book open are distinct
events. Time reflow extraction, source binding, SQLite integrity and foreign
keys, per-table checksums, study compatibility and reading setup individually.
Distinguish a wait on the library's in-process lock from a failed nonblocking
file lease. A periodic update identifies the active phase and its elapsed time.
An elapsed-time message makes no claim that work units have completed.

Each newly opened index undergoes source binding. A full verification
also runs SQLite integrity and foreign-key checks and verifies the
canonical content checksum. A local verification record can carry that
result over to subsequent server launches for the exact same index bytes.
SQLite can encode ordinary scalar rows for the same canonical checksum,
with the Python encoder available for other SQLite builds and storage
classes. Later requests reuse the already-open library session.
See [cached index verification](2026-11-29-cached-index-verification-design.md).

Keep stdout for the existing localhost address and JSON results. HTTP traces
use request numbers, fixed route labels, statuses and elapsed times. Keep
raw request URLs, query strings, submitted data and book text out of those
traces. The standalone task and main CLI share the same phase reporter.

Example workflow:

```sh
python -m epub_vocab prepare -b Myrk.epub -s de -t cs -o Myrk.llm.zip -v
# Give the package and its task instructions to Codex.
python -m epub_vocab validate -b Myrk.epub -r Myrk.response.zip -v
python -m epub_vocab ingest -b Myrk.epub -r Myrk.response.zip -o Myrk.index.sqlite3 -v
python -m epub_vocab serve -b Myrk.epub -i Myrk.index.sqlite3 -p 8765 -v
# After a correction, inspect compatibility before explicitly creating new progress:
python -m epub_vocab reconcile -i Myrk.previous.index.sqlite3 -n Myrk.index.sqlite3 -u Myrk.progress.sqlite3 -v
python -m epub_vocab reconcile -i Myrk.previous.index.sqlite3 -n Myrk.index.sqlite3 -u Myrk.progress.sqlite3 -o Myrk.updated.progress.sqlite3 -a -v
```

Validate takes exactly one of response or compiled index. Ingest always performs
validation itself even if validate was run earlier. Reconcile uses the specified
old/new generations and actual progress path. Without output/acceptance it only
reports; writing requires both. It never overwrites an input or existing progress
output, even with force. Identity splits/merges additionally require the explicit
mapping; changed language pairs require fresh progress instead. The package's
standalone
validation runner also has short/long help, input/output, verbose, and debug
options. Reconciliation example paths stand for the actual retained generation
and progress paths printed by the application, on supported filesystems. Example
paths with spaces are quoted in Windows/Cygwin documentation;
Python path handling must not depend on shell concatenation.

Normal output gives a concise outcome and relevant path/URL. Verbose shows
progress without dumping the book. Debug adds actionable technical information,
without enabling an interactive debugger or a live-reload mode. Success returns
0; usage errors 2; invalid source/index 3; I/O/runtime failures 4. Server
interruption after clean shutdown returns success. Diagnostics distinguish
unsupported book features, model-output errors, resource limits, and storage
failures rather than collapsing them into a generic exception.

## Suggested implementation dependencies

Prefer a small Python distribution compatible with the four runtime targets:

- Standard library for CLI, hashing, bounded ZIP/JSON processing, SQLite,
  loopback HTTP handling, and portable paths. A custom application handler may
  use `ThreadingHTTPServer`; it must implement the route/resource/origin controls
  above rather than expose the directory-serving handler.
- `html5lib` for tolerant HTML parsing with its ElementTree backend. Parse
  container/package/navigation XML with bounded, non-network XML handling.
- `fastjsonschema` for trusted JSON Schema Draft 7 validation and generated
  standalone validator functions. Turn default insertion off, use portable
  schema regexes, and disallow remote schema resolution. Generated-validator
  equivalence and no-dependency execution are required checks.
- Plain local JavaScript/CSS for the frontend. Test tooling may have extra
  dependencies; it is not part of the user's runtime requirements.

These are controller recommendations, not installed packages. Exact supported
versions/pins and generated-validator packaging are left to planning after
platform and license checks. Avoid introducing mandatory native-compilation
dependencies merely for parsing or validation. If a recommended dependency
cannot meet these portability requirements, use an equivalent implementation
while preserving the documented format and behaviour.

## Verification and acceptance evidence

The implementation plan must map every R01-R26 requirement and the approved
design defaults to checks. Meaningful fixture
tests, integration checks, and real browser/platform evidence have different
roles; none substitutes for the other.

Required automated checks:

- Private-fixture safety: source and all generated real-data artifacts remain
  ignored and absent from the staged/tracked delta; committed fixtures contain
  no copied private passages or annotations.
- Deterministic EPUB 2/3 extraction and chapter grouping; inline-split words,
  Unicode/umlauts/combining marks, soft hyphens, punctuation, multilingual tokens,
  internal links, footnotes, image paths, and words inside link/emphasis markup.
- Chapter ownership has no gaps/overlaps for text before the first target,
  nested parent introductions, duplicate targets, missing navigation, auxiliary
  documents, and separate footnotes. A note referenced from multiple chapters
  has one source owner and explicit study associations, with no duplicate card.
- Strict schema plus source/coverage/reference/table validation, including
  missing/extra spans, invalid segmentation/gaps, wrong-book indexes, duplicate
  conflicting records,
  truncation, unknown versions, malicious ZIP paths/resources, and full-book
  completeness. Generated validator and local validator agree.
- A gold-standard small German passage set with Czech annotations covering
  separable verbs at varying distances, ordinary uses of the same particle,
  phrases, overlapping expressions, irregular verbs/nouns, ambiguous senses,
  and function words. Expected analyses are reviewed linguistic fixtures, not
  copied mechanically from the implementation under test.
- Many-to-one split verbs and one-to-many fused words both validate: German
  contractions, a non-German contraction/clitic example, component grammar and
  shared grammar, exact source rendering, and individual save behaviour. Fused
  components are not forced into nonexistent substring offsets.
- At least one additional source/base language pair completes the preparation,
  ingestion, lookup, vocabulary-selection, and both-direction practice flow.
  Its compact grammar uses features demonstrating the language-neutral model. Verify
  that CLI options, schemas, persistence, labels, and answer checking contain no
  two-language restriction. Add Unicode/non-Latin and right-to-left text/location
  round-trip fixtures; these check representation, not an unaudited claim of
  universal linguistic accuracy or segmentation.
- A no-space-language passage has reviewed word boundaries, contextual lookup,
  and complete span coverage through the general path without an installed
  language-specific segmenter. Include mixed-language spans and combining marks;
  neither one giant whitespace token nor unconditional per-character splitting
  satisfies this test.
- Exactly one shared grammar record per lexical identity for repeated uses,
  distinct inflected spellings and senses; cover dictionary discovery, contextual
  linking, late registry repair and complete referential integrity. No occurrence
  duplicates shared grammar. Also verify idempotent word/phrase saving,
  per-sense/per-book state, chapter union behaviour, and safe failed reimport.
- Both directions, canonical/infinitive answer targets, permitted orthographic
  variants, wrong synonyms, case/diacritic errors under the approved grading
  policy, required noun articles/gender, wrong/missing noun articles or gender,
  blank answers, reveals, retries, and ambiguous-prompt/article masking.
- A non-noun/non-verb word and a canonical verb target in a language without
  infinitives complete typed practice. Gender-response conventions also work
  through the general-path inventory without a built-in language profile.
- Direction-specific prompts never display answer-only translations/glosses
  before grading; test two source entries sharing a base translation, a noun
  article separated by adjectives, fused article components, split particles,
  and repeated target occurrences. Reject identical visible prompts requiring
  different answers; review semantically unresolved cues separately.
- Edit an annotation text file, validate the extracted response directory,
  ingest it, and verify the corrected translation/form in the reader without
  another LLM run. ZIP and directory ingestion enforce equivalent validation,
  and failed corrections preserve the previous index and progress.
- Reimport with a nondefault external progress path, changed language pair,
  corrected answer/article, changed semantic identity, and presentation-only
  correction. Verify startup compatibility checks, retained generations,
  explicit reconciliation to a new file, selective resets with preserved Known
  state/history, and explicit split/merge mappings. No implicit migration or
  modification of either input progress file is allowed.
- Random rounds, adaptive correct/error transitions and decreasing frequency,
  separate direction histories, due/extra practice, empty/single-entry pools,
  and persistence across restarts with deterministic clock/random tests.
- Shared scheduling transitions cover rapid random/extra successes, authorized
  error retries, no-due/new/retry precedence, and empty/one/two/three-entry pools.
  New entries cannot starve reviews, and reviews cannot starve new entries.
- Distinct two-tab attempts against the same result revision advance it at most
  once. Known marking before/after answer submission, a displayed/queued stale
  card, and a stale explicit-selection revision never reinstate an entry or
  alter its schedule after Known. Different directions remain independent.
- CLI short/long aliases, help, verbose/debug, exit statuses, spaces/non-ASCII
  paths, port conflicts, read-only locations, transaction failures, and concurrent
  tab/duplicate request handling.
- Browser reader/vocabulary/practice flows at laptop and narrow screen widths,
  pointer hover and pinning, every-word lookup, word/phrase saves, keyboard word
  navigation/focus restoration, touch panel/grammar scrolling, resizing, reading
  position, virtual-keyboard usability, and safe book content handling.

Required acceptance evidence beyond unit tests:

- An end-to-end original EPUB -> preparation package -> actual LLM-produced
  full-book response -> Python validation/ingestion -> local reader/practice run.
  Synthetic expanded fixtures establish scale handling only, not LLM linguistic
  quality or real *Myrk*-class feasibility.
- A novel-sized genuine input and a documented, stratified linguistic audit
  across chapters and difficult constructions. Record the chosen model/tool
  environment and whether the one-job task completed without user-managed
  chapter exchanges. If the EPUB or capable environment is unavailable, this
  acceptance criterion remains explicitly unverified, not waived.
- A scale run records actual source-unit/lexeme/sense/grammar counts, output/database size,
  preparation/import/startup timings, peak process memory, and chapter/lookup
  latency on named hardware. Proposed responsiveness target: cached word lookup
  within 200 ms and chapter change within 2 s on the pilot device; report actual
  measurements and any proposed adjustment rather than inventing a benchmark.
- Offline operation verified with external networking unavailable: reader,
  grammar, selection, and practice remain functional after preparation. All
  requested assets must be local; external links only open on explicit action.
- Native Python/CLI checks on Windows, Cygwin, Linux, and Android/Termux, plus
  real desktop and Android browser interaction. Emulated viewport tests do not
  establish real touch, OS speech-to-text, or native platform compatibility.
- Native storage evidence checks progress defaults and explicit `-u` paths,
  real locking, transactional interruption/recovery, server/reconcile exclusion,
  and stopped-server index replacement. An unsupported shared filesystem yields
  a diagnostic, not a claim that a journal option supplies missing locks.
- Final review of the entire task delta and one independent completion audit
  for the substantial implementation. No release claim until all mandatory
  evidence exists or the user explicitly approves a changed acceptance scope.

## Boundaries and remaining builder discretion

This design does not add an integrated LLM provider, paid API use, a cloud
service, account synchronization, voice recognition engine, arbitrary synonym
grading, or a replacement ebook publishing format. Device speech-to-text is an
input method, and the interchange index accompanies the original EPUB.

The builder may decide module layout, SQL indexes, test framework, CSS details,
token ID spelling, byte limits, gesture thresholds, and individual route names
within these contracts. Substantive changes to book coverage, language
explanations, preparation workflow, grading, platform support, or offline use
require returning to the user rather than silently narrowing requirements.

Review the [implementation plan](../plans/2026-11-27-epub-vocabulary-trainer.md)
with the design defaults and practice policy called out there before starting
product work. The one-job whole-book trial gates reader and trainer development.

## Sources consulted

- [EPUB 3.3 specification](https://www.w3.org/TR/epub-33/): container, structured
  content, navigation, and reading-order definitions.
- [EPUB.js](https://github.com/futurepress/epub.js): existing renderer alternative.
- [Piper: Myrk ebook](https://www.piper.de/buecher/myrk-isbn-978-3-492-60259-4-ebook):
  pilot scale reference, 496 pages.
- [html5lib documentation](https://html5lib.readthedocs.io/en/latest/): pure Python
  parser and ElementTree integration.
- [fastjsonschema documentation](https://horejsek.github.io/python-fastjsonschema/):
  Draft 7 support, code generation, and configurable default insertion.
- [Python http.server](https://docs.python.org/3/library/http.server.html): handler
  and threaded-server facilities; local application controls are our own design.
- [Universal Dependencies format](https://universaldependencies.org/format.html):
  surface-token/lexical-component distinction used to check the fused-word model.
- [Unicode UAX 29](https://unicode.org/reports/tr29/#Conformance): boundary
  algorithms need appropriate tailoring; language-correct segmentation requires
  more than assuming default word boundaries.
- [SQLite locking](https://www.sqlite.org/lockingv3.html#how_to_corrupt_your_database_files):
  locking/filesystem assumptions require native evidence, not a journal-mode fix.
