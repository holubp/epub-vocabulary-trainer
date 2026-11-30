# Editable EPUB annotations

The [v1 format guide](../epub_vocab/contracts/FORMAT.md), [record schemas](../epub_vocab/contracts/v1.json)
and [synthetic examples](../epub_vocab/contracts/examples.json) are shipped with the
Codex preparation package. The code point and grapheme coordinates are derived
from the original EPUB by the versioned extractor. The source EPUB remains the
input for local validation. The prepared package includes the frozen text and
verifier, while the completed response includes the annotation streams.

For a local book:

```sh
python -m epub_vocab prepare -b "Local book.epub" -s de -t cs -o "Preparation task.zip" -v
python -m epub_vocab validate -b "Local book.epub" -r "response.zip" -v
```

Unpack the task in a private working directory and give `START.md` to Codex.
The package tool exposes `status` and `next` for checkpoints, `assemble`
for deriving both practice directions from the editable draft, and `validate`
for the final response. Keep the draft so changes to meanings or context can
be reassembled without another model run. Local validation accepts either
the returned ZIP or its editable directory and uses fresh EPUB extraction.

File and source validation are deterministic. Review contextual meanings,
phrase membership, language-specific grammar and practice ambiguity separately.

## Enable practice for a reviewed grammatical sense

Use `promote-practice` to add exercises to an existing response ZIP or
response directory. Review the complete set of occurrences linked to each
proposed sense, then choose a real example and distinguish its meaning from
existing cards in both directions. This is especially important when a word
has separate determiner and pronoun uses with the same translation.
Prepositions and both coordinating and subordinating conjunctions use the
same review format. Retain the construction that distinguishes the selected
use when choosing the source example and cues.

```sh
python -m epub_vocab promote-practice -b book.epub -r response.zip \
  -m reviewed-practice.json -o expanded-response.zip -v
```

Copy `response_fingerprint` from the JSON printed by
`validate -b book.epub -r response.zip -H`. The review document also has a
`senses` array and an `intents` array. Supply one
entry of each kind per promotion. Use IDs and canonical text offsets from
the original response. The example below uses illustrative IDs and offsets.

```json
{
  "response_fingerprint": "64 hexadecimal characters from validate",
  "senses": [{
    "id": "determiner-sense",
    "targets": {
      "source": [],
      "base": {
        "form": "canonical translation",
        "pos": "OTHER",
        "article": null,
        "gender": null,
        "variants": []
      }
    }
  }],
  "intents": [{
    "entry_type": "sense",
    "entry_id": "determiner-sense",
    "example_id": "example-group",
    "context": [{"block": "source-block", "start": 0, "end": 12}],
    "dependents": [],
    "source_cue": "Reviewed cue in the source language.",
    "base_cue": "Reviewed cue in the base language."
  }]
}
```

An optional `relinks` array takes objects with the component `id` and the
destination `sense`. Use it to move reviewed occurrences of a promoted
sense to an existing sense of the same lemma and language.
An object can also supply replacement `features` or `note` for that
occurrence. The selected sense must have the `grammatical` exclusion reason.

The command uses the reviewed base target as the translation, compiles both
directions, preserves existing card records, and checks the complete response
before publishing a new ZIP. Inspect the new cards in both directions.
Run `validate` and `ingest` with the original EPUB and a new index path.
Preview progress reconciliation before writing a separate copy. A pure
same-ID promotion should show two new directional fingerprints per sense
and zero learning resets. Check any locally confirmed practice corrections
that depend on the previous index revision.

## Correct an installed index

Edit the retained UTF-8 draft and assemble it with the original task package.
Run `validate` and `ingest` against the same EPUB. Keep entry IDs and lineage
for meanings whose identities are unchanged. Presentation changes can keep the
original schedule. A change to a learning fingerprint resets each affected
direction after approval. Existing attempts and answers stay in the history.
See the [commands for reviewing and copying progress](../README.md#review-and-copy-progress-after-a-correction).

When an edit adds, removes, splits or merges entry identities, supply a UTF-8
JSON mapping to `reconcile -m mapping.json`. Use the namespaces printed by the
comparison and the actual entry IDs in each index. For example, an old sense
can map to two senses with an explicit selection for each.

```json
{
  "old_namespace": "copy from the comparison report",
  "new_namespace": "copy from the comparison report",
  "changes": [
    {
      "old": [{"kind": "sense", "id": "old-sense"}],
      "new": [
        {"kind": "sense", "id": "first-new-sense", "state": "to_practise"},
        {"kind": "sense", "id": "second-new-sense", "state": "unreviewed"}
      ]
    }
  ]
}
```

Each affected entry can appear only once on each side. `kind` is `sense` or
`phrase`. The selection states are `unreviewed`, `to_practise` and `known`.
The `old` array can be empty when adding an entry and the `new` array can be
empty when removing one. A changed lineage requires a mapping for every entry.
A different EPUB or language pair starts a separate study.
