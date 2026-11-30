# Correct a translation in its passage

Status — approved.

## Approaches

- **Apply immediately.** Save a correction from the reader and show it on
  the next lookup of that occurrence. The user selected this approach.
- **Queue for review.** Flag the occurrence in the reader and apply the
  correction when rebuilding the index. This fits existing bulk editorial
  work and delays the correction during reading.

## Reader and vocabulary list

Put **Edit** on every word meaning and expression shown in a lookup. It works
in hover and pinned lookups and has the same action by tap and keyboard. Put
**Edit** on each row in the chapter and whole-book vocabulary lists. A list row
may represent several passages. Show the selected occurrence and let the user
choose a different one within the list's scope before saving.

Display the source passage with the relevant word or phrase parts highlighted.
Let the user mark the original translation wrong, enter a replacement, or
undo a correction. A wrong translation is labeled as flagged. A replacement
is displayed immediately at the selected occurrence. Linked parts of a split
verb or expression open the same occurrence correction. Word meanings and
expressions have separate edits.

## Storage and practice

Store corrections with the existing private, per-book study data. Use the
source coordinates, occurrence kind and original entry identity to verify
the exact target. Keep a correction bound to its original passage and apply
it after restart. A new index may reuse it when the same passage and entry
can still be verified. A correction with a missing or changed target stays
stored for review. Existing EPUB and index files remain valid, and the
normal study backup includes corrections.

If an exercise uses a flagged or corrected occurrence as its example, pause
that exercise until the replacement has a verified practice answer. Unrelated
examples and their schedules continue to work. A replacement takes effect in
reading whether or not it can also be used for grading. For a trainable
example, show the accepted answer and required article or gender in a separate
confirmation. Reuse the existing canonical source target and practice
validation. A valid confirmation updates both directions that use this example.
Keep attempt history, cancel an in-flight card if its answer or cue has become
stale, and restart only the schedule for a direction whose learning target
changed. Correcting a lookup-only occurrence does not create a new exercise.

## Acceptance

Test two uses of the same entry with different passages. Edit the first from
the lookup, and the second from the vocabulary list. Verify that the
corrections stay separate across chapters, tabs and a restart. Test split
forms, separate phrase edits, undo, stale submissions, and which schedules
change when grading changes. Keep real book data and correction evidence in
ignored private storage.
