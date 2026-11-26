# Offline EPUB vocabulary reader and trainer

Date: 2026-11-26

Status: builder-reviewed draft, awaiting user approval. Product implementation and
implementation planning have not started. The requirement IDs refer to
`../requirements-ledger.md`.

The initial independent builder check and the focused follow-up after the
multilingual, grading, and text-correction clarifications both reported
"nothing important left" before implementation planning. The user resolved the
six questions about grading, noun targets, known entries, contextual prompts,
table scope, and text-file corrections. These are design decisions/checks,
not implementation evidence; overall design approval is still pending.

## Intent and success

Read a foreign-language book with immediate, contextual help and practise its
vocabulary without an internet connection. The pilot is German reading with
Czech explanations and translation in either practice direction. Preparation
uses a user-selected LLM in Codex or a chat environment with file/tool support.
The reader does not select a model or require an LLM connection.

This is a multilingual application. German and Czech define the pilot and its
linguistic acceptance examples, not the set of languages the application allows.
Each prepared book has a configurable source language and base language.

The target is a full-length novel comparable to Michael Peinkofer's *Myrk*,
listed by its publisher at 496 pages. Page count is a scale reference, not an
observed word/token count. Full-book LLM processing has not been demonstrated.

A successful pilot includes a fully processed book, contextual lookup for every
word, correct treatment of phrases and separable verbs, shared grammatical
tables, and persistent per-book vocabulary practice. Merely rendering an EPUB,
validating JSON, or demonstrating a handful of annotated words does not satisfy
the goal.

## Confirmed user decisions

- A local Python server serves a browser on the same device through localhost.
  Android, native Windows, Cygwin, and Linux are target environments. Laptop,
  tablet, and phone interaction includes pointer, keyboard, and touch/gestures.
- The server is launched with a particular original EPUB and its prepared index.
- A Python preparation tool packages book data, instructions, output
  specification/schema, and validation tools for a user-chosen LLM.
- Source and base languages are configurable per book. Preparation, ingestion,
  schemas, reader explanations, and practice work with that configured pair;
  they must not restrict language choices to German and Czech.
- Preparation covers the whole book in one go. The user does not coordinate
  chapter batches. Codex/chat tool execution and generated files are allowed.
- All chapters are prepared before offline use. Runtime reading, explanations,
  grammar, and practice use local data.
- Every word supports lookup, including function words. Explanations include
  contextual meaning, base-language translation, the form in its sentence,
  conjugation/declension tables, and irregular forms where applicable.
- Phrases and disconnected constructions are explicit. `baut ... auf` is a
  use of `aufbauen`, rather than independent lookups for unrelated meanings.
- A distinct grammatical table occurs once in the index and is referenced from
  its occurrences. Word and phrase saving are separate actions; either or both
  may be saved.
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
- The German pilot grammatical table coverage described below is accepted.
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
  not a German/Czech enumeration. Schemas and grammar tables are language-neutral;
  language-specific features and paradigm inventories are data/profiles, not
  fixed German columns. Another source/base pair can use the same preparation,
  import, reading, and training workflow without changing the core application.
  German/Czech receives the pilot's detailed linguistic acceptance audit;
  successful operation with another pair does not imply its linguistic accuracy
  has received the same audit.
- Distinguish unreviewed, known, and to-practise entries. Track practice by entry
  and direction. Detailed behaviour is specified below.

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
and every table into browser memory. The server queries one chapter/entry at
a time. The browser does not download the entire novel's annotation database.

An annotation reimport cannot silently move or lose progress. Stable semantic
keys identify practice entries using language, lemma/phrase, part of speech,
and an explicit sense key within the book. Where those identities change,
ingestion reports the mismatch and keeps the previous working index and
progress usable until resolved. Automatic guesswork about changed senses is
not an acceptable migration.

## EPUB extraction and stable locations

Read the container's package metadata, reading-order spine, navigation, content
documents, and required local resources. EPUB 3 navigation and EPUB 2 NCX are
supported. Map navigation targets into reading order; chapter ranges follow
the finest usable navigable divisions, including divisions within a content
document. When navigation provides no usable divisions, fall back to reading-
order documents with explicit generated chapter labels. Report that fallback.

Use the same versioned extraction/tokenization code for preparation, ingestion,
and serving. The preparation manifest includes the EPUB's SHA-256, extraction
version, source/base languages, document order and hashes, chapter ranges, and
the expected token inventory. Serving a mismatched EPUB/index fails before the
reader opens. A changed EPUB is a different source identity even if the title
is identical.

Assign source document, block, and token identifiers deterministically. Tokens
have source ranges and chapter membership. Offsets use Python Unicode code
points; the server emits token identifiers into the rendered HTML, so browser
UTF-16 indexing is not used as a second definition of source location.

Extract logical words across inline markup. For example, emphasis inside a word
must not create two vocabulary entries. Preserve a mapping back to each original
text-node segment so all segments select the same token. Specify whitespace,
entity decoding, soft-hyphen, apostrophe, and internal-hyphen rules in the
versioned format and test them. Use NFC for canonical linguistic comparisons,
with mapping to original displayed text; do not silently rewrite the prose.

All lexical tokens, including articles, conjunctions, pronouns, prepositions,
proper names, and lexicalized numbers, receive a primary analysis. Punctuation
and purely structural whitespace are not independent vocabulary words. Mixed
languages are recorded explicitly, not assumed to be German because of the
book's main language. Tokenization must not assume every language separates
words with spaces. Use a language-aware segmentation interface with source
range mapping; additional segmentation strategies can be supplied without
changing the reader/index model. Diagnose an unavailable strategy rather than
silently claiming incorrect word boundaries. Text, language tags, and source
locations must support Unicode scripts and combining marks, and the UI must
respect the direction of displayed text.

Render a safe structured subset of the source with local image/resource
references and application styling. Preserve supported text and structure.
HTML cleaning and token wrapping must not corrupt emphasis, links, footnotes,
or source ranges. Chapter token counts and rendered text must agree with the
canonical extraction. Local chapter rendering is deterministic, not LLM output.

## Linguistic model and sharing

The interchange specification separates the following record types. Exact
field spelling and SQL indexes are left to implementation planning, but these
relationships and invariants are the contract.

| Record | Meaning and required relationships |
| --- | --- |
| Lexeme | Language, dictionary form, part of speech, gender/other lexical properties where applicable, and shared paradigm reference or explicit not-applicable reason. Homographs with different grammatical identities stay distinct. |
| Sense | A particular contextual meaning of a lexeme, base-language gloss/translation, stable per-book sense key, and canonical practice targets. Several occurrences can share a sense. |
| Paradigm | One grammatical table with labelled rows/features/forms, principal/irregular forms, alternatives or unavailable cells where applicable. Several senses/occurrences reference the same table. |
| Primary analysis | Exact ordered token IDs for one lexical use, lexeme/sense references, grammatical features, a base-language explanation of the sentence form, and per-component roles for disconnected constructions. |
| Phrase | Dictionary form of an expression, sense/translation and practice target, and lexical components where useful. It is independently savable. |
| Phrase occurrence | Exact ordered token IDs and relevant primary-analysis references for that expression in its passage. Its components can be nonadjacent and can overlap other phrase annotations. |

Every lexical token belongs to exactly one primary lexical analysis. Secondary
phrase memberships may overlap it. Ordinarily a primary analysis contains one
token; `baut ... auf` is a multi-token primary analysis for `aufbauen`, with
finite-verb and separable-particle component roles. Selecting either component
opens that contextual verb explanation and highlights both. A particle is not
misrepresented as an unrelated preposition just to produce an individual card.

Larger idioms can include that verb and other words. The explanation exposes
the relevant word/lexeme and each phrase as separate sections with separate save
actions. Saving one does not save the others, and knowing a word does not mark
an entire phrase known. Repeated saves are idempotent.

A word with different meanings has different sense entries. A repeated use of
the same meaning has one card in the book, with references to all its chapters
and example passages. A chapter vocabulary list includes a shared entry if it
occurs in that chapter, without duplicating its knowledge/history.

Store each grammatical paradigm once. Lexemes/analyses refer to it by ID;
occurrence records never embed full tables. Ingestion interns equivalent
paradigms by canonical content within their grammatical identity and rewrites
references to the single stored record. Contradictory definitions for the same
paradigm identity are validation errors, not candidates for arbitrary merging.
Tables are structured data, not HTML supplied by the LLM.

### Accepted German pilot table scope

This is the pilot's language-specific profile, not a schema limitation. Other
languages provide the grammatical categories and tables relevant to them using
the same record model; German tense/case inventories are not imposed on them.

The builder must turn this baseline into explicit required form inventories
with linguistic fixtures before implementing validation:

- Verbs: principal parts, auxiliary, separability/reflexivity, indicative forms
  for the six standard tenses, Konjunktiv I and II forms, imperative, infinitives,
  and participles. Mark irregular changes explicitly. Show active tables by
  default; explain a passive construction where it occurs and link its lexical
  components. Voice expansion is not a reason to duplicate tables per passage.
- Nouns: gender, the four cases in singular and plural, including irregular
  plurals, stem changes, and weak-noun behaviour where applicable.
- Adjectives: degrees of comparison and strong/weak/mixed attributive declension
  over the relevant cases, genders, and numbers, with exceptions.
- Pronouns, articles, and inflecting determiners: the relevant case/gender/number
  inventory, including person where applicable.
- Invariable words: contextual grammar and an explicit explanation that there
  is no inflection table. Defective paradigms mark unavailable cells explicitly.

The same paradigm is shown from all relevant occurrences. The reader may
initially collapse its sections to avoid covering the passage, but full stored
tables are accessible offline. A missing table for an inflecting entry is not
treated as an invariable word.

## Whole-book preparation contract

One preparation invocation produces a single package for the complete book.
One user-started LLM task consumes it and returns a complete response package.
The LLM may inspect files in sections, run Python, generate data files, and
repair validation errors inside that task. This does not require the user to
coordinate chapter exchanges or accept a partial book. It also does not mean
the entire expanded index must be printed in one text response.

The preparation package contains:

- A top-level task instruction with source/base language, whole-book completion
  requirements, available files, and precise run/return commands.
- The immutable source manifest and canonical book text/token inventory, with
  chapter boundaries and sufficient surrounding context for linguistic work.
- Human-readable format specification, versioned JSON Schema Draft 7 files,
  expected file inventory, and small valid/invalid examples, including a
  separable verb, an idiom, and an irregular form.
- A standalone validation command with its project-generated schema validators
  and semantic checks, executable using standard Python in the LLM environment.
  It takes the returned package and preparation manifest as explicit inputs.
- Output templates and a completion checklist that requires successful
  full-inventory validation and counts for all chapters, not an LLM assertion
  that the book is complete.

The response package contains a manifest plus JSON/JSON Lines for lexemes,
senses, paradigms, primary analyses, phrases, and phrase occurrences. Large
record streams use JSON Lines for bounded-memory validation. The manifest binds
the result to the source hash/extraction version and records counts, language
pair, format version, and preparation provenance. Provenance may report the
user-chosen model/environment, without embedding credentials.

Corrections do not require editing SQLite or repeating whole-book LLM analysis.
The user extracts the response if necessary, edits its text annotation records,
then validates and ingests that directory to rebuild the compiled index.
Keep source IDs and source identity intact. Validation derives/checks record
counts and reports any changed entry identities that need progress migration.
Document this workflow with an example translation or grammatical-form fix.
The text files remain authoritative after successful ingestion.

Instructions require contextually chosen senses and detection of expressions
and split constructions. Bulk filling every token with a generic dictionary
translation, placeholder grammar, or an unanalysed status does not meet the
task. Tools can perform deterministic extraction and data assembly; the task
still requires linguistic analysis. The model must not replace book text,
invent source IDs, ignore function words, or finish after selected chapters.

Prepare reports actual content size, token/word counts, chapter counts, and
estimated artifact overhead. An exact provider context/output estimate is
reported only if that provider's tokenizer/limits are supplied and verified;
otherwise it is labelled unknown. There is no promised universal model
compatibility or automatic switch to another provider/account/API.

Feasibility at the pilot scale is an explicit validation gate. Tool-written
files remove the need to print all output in chat, but do not establish that a
chosen LLM can analyse a full novel accurately in one job. Test that workflow
with a suitable actual novel before claiming the pilot complete. If the chosen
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
3. Source identity, languages, extraction version, full document/token
   inventory, and exact surface/range matches against a fresh EPUB extraction.
4. Referential integrity and semantic structure: all referenced entries/tables
   exist, all lexical tokens have exactly one primary analysis, no extra source
   tokens appear, disconnected group roles and ordering are valid, and all
   required paradigm cells exist or have an applicable unavailable reason.
5. Chapter/entry memberships, book-wide deduplication, stored practice targets,
   and completion counts derived from records rather than trusted manifests.
   Ensure a practice target belongs to its actual book entry; additional
   synonym targets are not automatically accepted.

Errors identify file, record/JSON path, source chapter/token when available,
and expected versus actual values. Return a nonzero status and optional report.
No incomplete or invalid book is made available for normal reading.

Structural and source validation cannot prove that every translation, grammar
analysis, or phrase detection is linguistically correct. Separate linguistic
fixtures and a recorded pilot audit establish that evidence; do not label
schema validation as language correctness. Explicit placeholders and missing
analyses fail validation, while subtle linguistic errors need linguistic review.

Ingest validates everything before promoting a new index. Build into a temporary
file on the destination filesystem, enforce database foreign keys and content
invariants, close/sync it, then publish atomically. Failure keeps the existing
working files intact. The original EPUB and progress file are never overwritten
as a side effect. Existing output replacement requires an explicit CLI option.

Serve checks the compiled index version/integrity and source identity before
accepting a browser session. It does not execute database extensions, HTML,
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
  panel scrolls for long grammatical tables without moving the passage.
- Keyboard: the reader is a manageable Tab stop, not thousands of separate
  mandatory stops. Enter activates word navigation; arrow keys move between
  words; Enter opens the explanation. Tab reaches its word/phrase save actions
  and table controls. Escape closes and restores the originating word focus.
  Ordinary scrolling and input editing keep their normal key behaviour outside
  word navigation. Provide visible instructions and accessible labels.
- Preserve native text selection, long-press, scrolling, and pinch zoom. A
  horizontal swipe over the passage can change chapters only when it is clearly
  horizontal and not a selection, control interaction, or table scroll. Buttons
  provide the equivalent action. Gesture thresholds are left to the builder.

The desktop explanation is an adjacent panel. At narrow widths it becomes a
bottom panel with an accessible dialog/focus policy, a visible close action,
and a bounded height. Use capability checks as well as width: touch tablets,
hybrid laptops, and external keyboards must remain usable. A pointer-enabled
small screen must still be able to click rather than depending on hover.

An entry shows contextual translation, dictionary form, source form, grammatical
explanation, connected components/phrase meanings, source sentence, and table
sections. Explain that principal forms and inflection tables belong to the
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

Known entries are excluded from the two pools until the user marks them to
practise again. Successful practice alone does not silently set the explicit
Known selection state. Entries with reliable recall stay in the adaptive pool
and return occasionally. If an unreviewed entry is attempted, it becomes
To practise so that its subsequent history is retained in the saved pool.

Selection state is shared across chapters of this book; chapter filtering
changes which entries appear, not the identity of the entry. Direction-specific
recall history remains separate. New books begin independently.

## Typed answers, feedback, and scheduling

Each card specifies the target language and whether it expects a verb infinitive,
noun dictionary form with article/gender, or complete phrase. Use the original
word/phrase sense from the book. For verbs, a stored infinitive is an accepted
canonical answer; inflected production is not required as a hidden test of
conjugation.

Accepted checking rule: normalize NFC, trim outer whitespace, and collapse
repeated internal whitespace. Preserve case, accents, umlauts, and the distinction
between German sharp s and `ss`. Store the exact accepted target and explicitly
defined orthographic variants; a meaning-equivalent synonym is not a variant.
Noun practice includes article/gender according to the target language. German
noun production requires the correctly gendered article plus dictionary noun,
for example `der Wald`; a bare `Wald` is incomplete. A wrong or missing required
article is incorrect. Where the language has grammatical gender but no articles,
the language profile supplies an explicit labelled gender response alongside
the typed noun. Languages without grammatical gender do not invent one.
Prompts, stored answer targets, feedback, and scheduling cover the whole noun
answer; feedback shows the dictionary form and relevant article/gender.

In source-to-base practice, the prompt is the source-language entry and the
target is its canonical base-language translation from the index. In
base-to-source practice, the prompt is that base-language translation and the
target is the book's source-language entry, with infinitives accepted where
applicable. Labels and answer-field language metadata come from the configured
pair. DE-CZ and CZ-DE are examples of these directions in the pilot, not fixed
practice modes. Word forms, articles, and capitalization behaviour must follow
the entry's language rather than universally applying German rules.
Ambiguous prompts show the base-language contextual gloss and book/chapter cue;
offer the source sentence with the target and all linked components blanked.
Do not require the learner to guess which of several identical prompts was
selected, or expose the target through an unblanked separable particle. For noun
production, mask the target article and explicit target-gender labels as well.

Check locally on submit. A wrong answer shows the expected target and retains
the attempt as incorrect. Revealing/skipping is not a successful recall. Only
the first submitted result for an attempt affects scheduling, and retries of
the same request do not create extra successes. Device speech-to-text writes
ordinary text into the same input and follows the same checking rules.

Random mode shuffles eligible entries without replacement in a round, then
starts a new shuffled round while entries remain. Correct and incorrect results
are recorded even in random mode, so future adaptive sessions can use them.

Proposed initial adaptive algorithm is intentionally explicit and testable:

- State per entry/direction includes successful streak, last result, and next
  due time, with immutable attempt events as evidence.
- Correct streak intervals: 10 minutes, 1 day, 3 days, 7 days, 14 days, then 30
  days; further consecutive successes keep the 30-day interval.
- Incorrect or revealed/skipped answers reset the streak and schedule retry
  after 2 minutes. They are eligible after two intervening cards if no due cards
  remain, so a short session can still revisit a mistake.
- Select due entries in ascending due-time order with shuffled ties; unreviewed
  entries have no successful history and are eligible immediately. Do not show
  the previous entry again while another eligible entry exists.
- When nothing is due, show that state and offer an explicit extra-practice
  round over the eligible pool. Extra practice samples entries with inverse
  interval weights, so reliable words are less frequent, with a positive weight
  for every eligible entry. An early correct answer does not advance a streak
  or postpone its existing due time; an early error still resets it.
- Use an injectable clock/random source in tests and UTC timestamps in storage.
  Never claim a cognitive/scientific efficacy beyond the observed behaviour.

This is a controller proposal, not a user-selected scheduling algorithm. The
builder can change internal representation but cannot remove random mode,
direction selection, typed answers, or the decreasing frequency requirement.

## Persistence and local server

Use separate read-only annotation and mutable progress databases. Progress
includes book fingerprint, stable entry keys, knowledge state, source reading
location, practice sessions/attempt IDs, results, and per-direction schedules.
State changes are transactions. Duplicate save/answer requests are idempotent;
concurrent tabs must not lose updates or score one attempt twice. Choose a
SQLite locking mode compatible with Android shared storage and Cygwin; do not
assume a particular filesystem supports WAL/shared-memory behaviour. Document
the chosen database location and how to back it up with the server stopped.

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
`ingest`, and `serve` subcommands. This is a naming proposal; it implements the
separate user-facing tasks without requiring platform-specific launch scripts.
Every public option, including any added later, has a short and long form.
Common options work at the root and subcommand level.

| Option | Purpose |
| --- | --- |
| `-h`, `--help` | Contextual usage and examples. |
| `-V`, `--version` | Product and format version. |
| `-v`, `--verbose` | Progress, counts, phases, and timings to stderr. |
| `-d`, `--debug` | Verbose diagnostics plus technical exception/source-location details. |
| `-b`, `--book` | Input original EPUB. |
| `-s`, `--source-language` | Preparation source language; use EPUB metadata when unambiguous, otherwise require a value. |
| `-t`, `--base-language` | Preparation base language, such as `cs`. |
| `-o`, `--output` | Preparation ZIP, ingestion index, or optional validation report according to command. |
| `-r`, `--response` | Returned LLM response ZIP or editable directory for validation/ingestion. |
| `-i`, `--index` | Compiled index for validation/serving. |
| `-u`, `--user-data` | Progress database; defaults to a book-specific sibling file next to the index. |
| `-p`, `--port` | Local server port. |
| `-f`, `--force` | Explicit replacement of an existing generated output, where supported; never a blanket deletion. |

Examples of the intended workflow (not currently implemented):

```sh
python -m epub_vocab prepare -b Myrk.epub -s de -t cs -o Myrk.llm.zip -v
# Give the package and its task instructions to the chosen Codex/chat environment.
python -m epub_vocab validate -b Myrk.epub -r Myrk.response.zip -v
python -m epub_vocab ingest -b Myrk.epub -r Myrk.response.zip -o Myrk.index.sqlite3 -v
python -m epub_vocab serve -b Myrk.epub -i Myrk.index.sqlite3 -u Myrk.progress.sqlite3 -p 8765 -v
```

Validate takes exactly one of response or compiled index. Ingest always performs
validation itself even if validate was run earlier. The package's standalone
validation runner also has short/long help, input/output, verbose, and debug
options. Example paths with spaces are quoted in Windows/Cygwin documentation;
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

The implementation plan must map every R01-R24 requirement and the approved
design defaults to checks. Meaningful fixture
tests, integration checks, and real browser/platform evidence have different
roles; none substitutes for the other.

Required automated checks:

- Deterministic EPUB 2/3 extraction and chapter grouping; inline-split words,
  Unicode/umlauts/combining marks, soft hyphens, punctuation, multilingual tokens,
  internal links, footnotes, image paths, and words inside link/emphasis markup.
- Strict schema plus source/coverage/reference/table validation, including
  missing/extra tokens, wrong-book indexes, duplicate conflicting records,
  truncation, unknown versions, malicious ZIP paths/resources, and full-book
  completeness. Generated validator and local validator agree.
- A gold-standard small German passage set with Czech annotations covering
  separable verbs at varying distances, ordinary uses of the same particle,
  phrases, overlapping expressions, irregular verbs/nouns, ambiguous senses,
  and function words. Expected analyses are reviewed linguistic fixtures, not
  copied mechanically from the implementation under test.
- At least one additional source/base language pair completes the preparation,
  ingestion, lookup, vocabulary-selection, and both-direction practice flow.
  Its paradigm uses features that demonstrate the generic table model. Verify
  that CLI options, schemas, persistence, labels, and answer checking contain no
  two-language restriction. Add Unicode/non-Latin and right-to-left text/location
  round-trip fixtures; these check representation, not an unaudited claim of
  universal linguistic accuracy or segmentation.
- Exactly one stored paradigm for repeated uses, idempotent word/phrase saving,
  per-sense/per-book state, chapter union behaviour, and safe failed reimport.
- Both directions, canonical/infinitive answer targets, permitted orthographic
  variants, wrong synonyms, case/diacritic errors under the approved grading
  policy, required noun articles/gender, wrong/missing noun articles or gender,
  blank answers, reveals, retries, and ambiguous-prompt/article masking.
- Edit an annotation text file, validate the extracted response directory,
  ingest it, and verify the corrected translation/form in the reader without
  another LLM run. ZIP and directory ingestion enforce equivalent validation,
  and failed corrections preserve the previous index and progress.
- Random rounds, adaptive correct/error transitions and decreasing frequency,
  separate direction histories, due/extra practice, empty/single-entry pools,
  and persistence across restarts with deterministic clock/random tests.
- CLI short/long aliases, help, verbose/debug, exit statuses, spaces/non-ASCII
  paths, port conflicts, read-only locations, transaction failures, and concurrent
  tab/duplicate request handling.
- Browser reader/vocabulary/practice flows at laptop and narrow screen widths,
  pointer hover and pinning, every-word lookup, word/phrase saves, keyboard word
  navigation/focus restoration, touch panel/table scrolling, resizing, reading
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
- A scale run records actual token/entry/table counts, output/database size,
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

After builder review, present this document with the controller-made scope and
default choices called out for user approval. The next step after approval is
the Superpowers writing-plans skill, not product scaffolding or installation.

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
