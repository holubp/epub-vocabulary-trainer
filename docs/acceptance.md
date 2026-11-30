# EPUB Vocabulary Trainer acceptance

The goal checkpoint records what has been implemented and verified. Keep real
book sources, generated annotations, excerpts, metrics and detailed linguistic
audit notes in the ignored private directory.

## Browser preview check

Run the [preview command](../README.md#preview-an-unfinished-draft) on
the same device as the browser. Choose a chapter marked partial so the same
session exercises both reviewed and pending paragraphs. Record browser,
operating system, input method and the outcome of each check.

| Input or feature | Expected result |
| --- | --- |
| Mouse or touchpad | Hover opens lookup. Clicking pins it while the pointer moves to grammar or source context. |
| Keyboard | Tab reaches the passage, arrows move between words, Enter opens lookup, Tab reaches its controls and Escape returns to the word. |
| Touch | Tap opens lookup and an outside tap closes it. Horizontal swipes change chapters, while vertical scroll, long-press selection and pinch zoom retain their usual behavior. |
| Split verb and phrase lookup | Either split component opens the same dictionary form. The source passage highlights linked parts. A phrase appears separately from its component meanings. |
| Reading position | The text-size controls retain the visible passage. Refresh and browser Back or Forward restore the saved passage in the current tab. |
| Vocabulary | Switching between chapter and whole-book scopes changes the list. Filtering finds source or translated terms. Selecting a result opens the corresponding passage and lookup. |
| Partial coverage | Reviewed words remain interactive. Pending paragraphs stay readable and the chapter picker displays the coverage status. |
| Local-only session | With external connectivity disabled and the server running, open the reader, change chapters and look up a word. |

Use the authored EPUB fixtures for internal links, footnote return and table
scrolling if the real pilot lacks those features. The Python HTTP and scripted
reader tests complement these checks. Device rendering and input require a
native browser. This preview checks reading and lookup on the current draft.
The whole-book gate and the trainer acceptance below still apply.

## Automated browser checks

Where Playwright and its browser are already available, run the authored
fixture suite from the repository root.

```sh
npx --no-install playwright test tests/browser/reader.spec.mjs
```

The suite starts its own loopback servers with temporary fixtures. Set `PYTHON`
to select the interpreter if needed. Record the browser build and any failed
checks. On Android, repeat the tap and swipe checks with the native browser,
rotate the device, and check that the typed input and action buttons remain
usable with the virtual keyboard and the device's dictation enabled.

## Indexed reader and trainer in a native browser

Start the [indexed server](../README.md#open-a-prepared-book) with a separate
test progress file. Record the operating system, Python, browser, input method
and progress filesystem.

- Save a word from a lookup in one tab. Open chapter vocabulary in a second
  tab and confirm that the saved word is listed. Switch to whole-book scope,
  reverse the direction, and hide the answers. Mark the word Known and confirm
  it disappears. Reopen the lookup and confirm Known. Restart the server and
  confirm the same state.
- Open a practice card in one tab, mark its entry Known in the other tab,
  and submit the old card. Confirm cancellation. Reload practice and check
  the entry is absent.
- Save a split verb for practice, then use **Edit** to replace its translation.
  Both halves should show the correction. Enable **Only words I corrected**
  in chapter and whole-book vocabulary and follow the headword to the edited
  passage. Undo the replacement from the filtered list and verify that the
  row disappears.
  Flag a translation that appears in a current practice example and verify
  that submission of the old card is cancelled.
- With external networking disabled and the local server still running,
  navigate chapters, open a lookup, save a word, and grade a typed answer.
  Record whether the browser loaded any resources from outside loopback.
- On a physical phone or tablet, tap and swipe, rotate, scroll the
  explanation, and try text selection and pinch zoom. Use the virtual
  keyboard and device dictation in the answer field.

## Whole-book preparation gate

1. Verify that the EPUB, working directory and target files are under ignored
   `private/`. Use `python -m epub_vocab prepare` to freeze the full EPUB and
   retain its source manifest.
2. Use the packaged instructions in one user-started Codex job. Record the
   configured model, effort and speed where observable. Use the same shared
   lexicon through both passes. Checkpoints, file operations and tool calls
   inside the job are fine. Start the whole-book trial without reusing the
   earlier excerpt's answers.
3. Require a complete response ZIP. Run the packaged validator and
   `python -m epub_vocab validate` against the original EPUB. Both must
   confirm full coverage, complete phrase review and both directions for
   each trainable entry. Store actual counts, elapsed time and resource limits.
4. Check at least ten analysis groups in each of five separated sections, plus
   difficult split verbs, fused constructions, names, irregularities, idioms,
   plural-only nouns and practice ambiguity if present. Record the source
   references, findings and any repairs. Check untrainable entries for
   adequate lookup explanations and justified exclusions.
5. A stopped or incomplete run remains a checkpoint. Record what remains and
   the precise cause. Develop and test application code against authored fixtures while annotation
   proceeds in parallel. Ingest the real pilot only after the whole-book gate passes.

Later acceptance also includes native Python and browser interaction, an
offline read/practice run, safe transfers and corrections, scale measurements,
and an independent final review. Follow T04–T11 in the
[implementation plan](superpowers/plans/2026-11-27-epub-vocabulary-trainer.md).
