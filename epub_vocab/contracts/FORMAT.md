# Annotation format v1

Each response is a ZIP with a flat file inventory, or an editable directory
with the same files. Use strict UTF-8 JSON and one JSON object per line in each
JSONL file, including the last newline. Empty streams are allowed when the
book has no entries of that kind. See `v1.json` for the complete Draft 7 record
schemas. All IDs are opaque except the immutable IDs furnished with the source.

## Source and draft

The source manifest binds the EPUB hash, extraction/segmentation versions,
language pair and annotation lineage to frozen paragraphs, grapheme boundaries
and chapter ownership. Offsets count Python code points in the canonical text,
from zero, with an exclusive end. Do not edit source files.

Copy the draft template, which contains the following files.

- `profiles.json` holds language inventories. Use the built-in German and Czech
  conventions where applicable. Add inventories for other languages, including
  article use, grammatical genders and appropriate compact verb form names.
- `provenance.json` records model, effort and speed or null when unobserved.
- `surfaces.jsonl` takes explicit ranges for lexical, punctuation and space
  units. Together they partition each paragraph. Optional `language` states
  the language of a particular word. For German prepared candidates, enter
  `{"block":"<source block ID>"}` in `candidate-blocks.jsonl` instead of
  supplying custom ranges for that paragraph.
- `grammar.jsonl` and `lexemes.jsonl` hold shared grammar and dictionary words.
  One grammar row gives labelled forms, features, number, article/gender,
  regularity, a short irregularity note and reasons for unavailable forms.
  The German article is `die` and singular gender is null for explicitly
  plural-only nouns. A lexeme references its grammar row.
- `senses.jsonl` holds a short gloss and, when useful, canonical translation.
  Trainable entries have a base form with its part of speech, article and
  gender where applicable. Source answer form comes from the lexeme. The
  variant lists contain approved spelling variants only. Lookup-only
  meanings give a supported reason and may reference a separate phrase.
- `groups.jsonl` owns each lexical surface exactly once. `components.jsonl`
  connects each analysis to a lexeme, sense and explicit roles on group
  surfaces. Disconnected word parts can share one analysis. A fused surface
  can have several analyses on the same exact range. Grammatical features
  and the note explain the form in the sentence.
- `phrases.jsonl` holds meanings/targets for independently savable phrases.
  `phrase-uses.jsonl` lists occurrence spans and their actual components.
  `reviewed-blocks.jsonl` contains one block ID per examined paragraph.
- `practice-intents.jsonl` supplies one choice per trainable sense or phrase.
  Choose a group or phrase occurrence for `example_id`. Use full source
  ranges as context, in reading order. Give all gender-revealing source
  surfaces, including agreeing adjectives, in `dependents`; the assembler
  masks them and all occurrences of the same source word or phrase in the
  shown context. Use language-appropriate `source_cue` and `base_cue`
  only when needed to distinguish the expected answer.

## Returned response

`assemble` writes the response `manifest.json`, `profiles.json` and these
streams: surfaces, grammar, lexemes, senses, groups, components, phrases,
phrase-uses, reviewed-blocks and practice. It fills source binding, actual
file record counts and derived practice rows. The rows carry the exact
canonical response, optional allowed variants, the gender contract, separate
visible cue, context and masks, and learning/prompt fingerprints.

To correct an annotation later, work on a copy, retaining the source binding
and stable IDs. Validate the edited directory with the same validator as
the ZIP. Recompute derived practice rows from the editable working draft
whenever a changed meaning, target or context requires it. Structural
validation checks coverage, reference integrity and deterministic masking,
while translation quality and meaning distinctions require linguistic review.

The v1 JSON Schemas and generated checks are maintained by the application.
The response never supplies executable code or schema authority.

`examples.json` contains short schema-checked synthetic records for split
verbs, fused words, an irregular form, Japanese segmentation and an idiom.
The examples use invented source and entry IDs. Their valid/invalid flags
describe schema validation, while the complete response validator also
checks the relationships and exact source positions.

Keep editorial gloss wording separate from any added `meaning` distinction
in a sense or phrase. The canonical source and base targets and optional
`meaning` determine the learning fingerprint. Edit `meaning` when a
correction changes the sense despite keeping its canonical targets.
