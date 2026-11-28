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
