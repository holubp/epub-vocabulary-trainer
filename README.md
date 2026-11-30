# EPUB Vocabulary Trainer

Read a prepared EPUB in your browser. Look up words and expressions in context,
save vocabulary as you read, and practise typed answers in either language
direction. The reader and trainer run offline on the same device as the Python
server.

## Open a prepared book

Use Python 3.11 or later. From the repository folder, run one of these commands.

**Choose from a folder of prepared books**

```sh
python -m epub_vocab serve --library "path/to/prepared-books"
```

Put each `.epub` and its compiled SQLite index directly in that folder. The
server pairs files by the EPUB fingerprint, so the filenames can differ. It
recognizes `.sqlite3`, `.sqlite`, and `.db` indexes and retained revisions
created by `ingest --force`. Open the printed localhost URL and select a book.
Use **Library** on the book overview to switch books. Restart the server after
adding files to the folder.

**Open a single book**

```sh
python -m epub_vocab serve --book "book.epub" --index "book.sqlite3"
```

Open the printed URL in a browser on the **same device**. The default address
is `http://127.0.0.1:8765/`. If that port is busy, add `--port 8766` and use
the new address. Press Ctrl+C in the server terminal to stop it. The app
requires no Python runtime dependencies. On Windows, use `py -3` if that is
how you run Python 3.

## Read and save vocabulary

- In **Book overview**, choose **Continue reading**. Use **Book overview**
  in the chapter toolbar to return from any chapter.
- Hover over a word for a quick lookup, click to keep it open, or tap on a
  touchscreen. With a keyboard, Tab into the passage, use the arrow keys to
  move between words, and press Enter to open the lookup. Escape closes it.
- Sentence punctuation wraps with its word. Select the word itself to open
  the lookup.
- **Click or tap the translation itself** to save a word. To save a phrase,
  click its translation in the **Expression** section. Saving changes the
  status to **To practise**.
- Open **Chapter vocabulary** for the saved entries in the current chapter,
  or choose **Vocabulary A–Z** from the overview for the saved entries in the
  whole book. Both lists show only words and expressions marked **To practise**.
  Select **Only words I corrected** to see saved words and expressions with
  a replacement translation in the selected scope. Each meaning appears once.
  Select its headword to revisit the corrected passage. Flagging a translation
  for review or undoing its replacement leaves that passage out of the filter.
  Choose the direction to sort by the language you want to see first.
  Articles are displayed alongside headwords, so *das Bein* appears under **B**.
  Use **Hide answers** to test yourself with the first language visible.
  **Mark known** or **Clear** removes an entry from the list.
- Expand **In the book** to see the original passage and highlighted
  components. Use **A−** and **A+** to adjust reading text. On a touchscreen,
  swipe horizontally across the passage to change chapters.

### Save a grammatical word for practice

Select the word in the passage and click or tap its translation. This also
works when an existing index lists a preposition, conjunction, determiner,
pronoun, particle or auxiliary as a grammar reference. If the annotation
gives several alternatives, a multiword translation or only an explanation,
enter the single answer you want to practise in that passage and select
**Practise**. A flagged translation needs a correction first.

Your progress database stores the chosen passage and answer. The word appears
in **To practise** for the whole book and for chapters where that meaning
occurs. Both practice directions use the saved example. You can use your
existing EPUB and index.

### Fix a translation

In an indexed study session, select **Edit** beside a word meaning or
expression in the lookup or vocabulary list. From the list, choose the passage
you mean. Check the highlighted words,
then choose **Flag as wrong**, **Save replacement**, or **Undo correction**.
A replacement appears as soon as you save it. Other passages keep their own
translations.

If the edited passage is your practice example, the card pauses. For a
grammatical word you added from the passage, reopen the word and select
the corrected translation to resume. For a card supplied by the book index,
select **Confirm a verified practice answer** in the editor, check the
accepted form and any required article or gender, and save. Shared or
ambiguous questions can remain paused while the corrected
translation is available for reading. A new index revision may need you to
confirm the answer again. Your backup of the progress database includes these
edits and your practice history.

## Practise

For the entire book, choose **Practise whole book** in the overview. For the
current chapter, choose **Practice** beside **Chapter vocabulary**. The
practice dialog lets you change the scope and direction before starting.

| Setting | Choices |
| --- | --- |
| Scope | **Current chapter** or **Whole book** |
| Direction | Either direction for the book's configured languages |
| Vocabulary | **To practise** for saved entries, or **All words except Known** for every eligible entry you haven't marked known |
| Mode | **Random** or **Adaptive**, which schedules well-recalled words less often |

Press **Start** and type the answer. You can also use your device keyboard's
dictation in the same answer field. Follow the card's article or gender
prompt where shown. Spelling, capitalization, and accents are checked.

## Prepare an EPUB from scratch

The preparation workflow takes a reflowable EPUB 2 or EPUB 3, a source
language, and the language you want for meanings and practice. The example
uses German and Czech. Create the `private/` directory first and keep the
original book, preparation files, and generated results there.

1. Create the Codex task package.

   ```sh
   python -m epub_vocab prepare -b "private/book.epub" -s de -t cs -o "private/book-task.zip"
   ```

2. Unpack the ZIP privately. Open its `START.md` in a Codex session that can
   access the unpacked task. Follow the packaged instructions to obtain a
   complete `response.zip` for the book. Keep the editable draft for corrections.
3. Validate the response and compile it to a local index.

   ```sh
   python -m epub_vocab validate -b "private/book.epub" -r "private/response.zip"
   python -m epub_vocab ingest -b "private/book.epub" -r "private/response.zip" -o "private/book.sqlite3"
   ```

4. Run `python -m epub_vocab serve -l private` or use the single-book command
   above. Reading and practice after preparation use the EPUB and index
   without contacting Codex.

See the [annotation workflow](docs/annotation-format.md) for the format,
portable validation, and editing instructions. This reader supports
reflowable books. Required fixed-layout, encrypted, and other unsupported
content is reported during extraction.

### Preview an unfinished draft

Run the preview with the original EPUB, the unpacked task's `source/`
directory, and the current Codex draft directory.

```sh
python -m epub_vocab preview -b "private/book.epub" \
  -s "private/unpacked-task/source" -w "private/draft"
```

The chapter picker labels partial and pending chapters. Reviewed words open
lookups and pending paragraphs remain readable. The preview loads a snapshot
at startup. Restart it after editing the draft. Saved vocabulary and practice
are available when you switch to a complete indexed study session.

## Verify a book index

The server runs a full check the first time it opens an EPUB and index.
On later launches, it hashes the index file and reuses the successful check
if the file, EPUB, revision, and validator version match. Verification records
are local and separate from the book and progress. For inputs under this
repository's `private/`, the records also stay there.

Use `-F` or `--full-verify` with `serve` to run a fresh check when the book opens.
In library mode this applies to each book when first selected.

```sh
python -m epub_vocab serve --library private/ --full-verify
python -m epub_vocab validate -b private/book.epub -i private/book.sqlite3
```

Use `--verbose` to see whether the server ran a full check or reused a
verification record. Close the server before replacing or editing an index.

## Back up or correct a study

To add exercises for reviewed lookup-only grammatical meanings, use
`promote-practice` with the retained response and a reviewed list of examples.
[Practice promotion workflow](docs/annotation-format.md#enable-practice-for-a-reviewed-grammatical-sense)

The server prints the progress database path. Each book and language pair has
its own default file. For single-book mode, pass `--user-data` to choose a
different file. If an input is in the repository's `private/` directory,
its progress also stays under `private/`.

To back up or move a study, stop the server and copy the EPUB, index, and
progress database. Start the reader with the copied EPUB and index and pass
the copied progress file with `--user-data`. Verify your position and
vocabulary before replacing the originals.

### Review and copy progress after a correction

After editing the draft, assemble and validate it, then ingest to a new index
path. Stop servers using the indexes or progress file and keep a backup.
The first command previews the impact. The second writes a new progress copy.

```sh
python -m epub_vocab reconcile -i "book.sqlite3" -n "corrected.sqlite3" -u "progress.sqlite3"
python -m epub_vocab reconcile -i "book.sqlite3" -n "corrected.sqlite3" -u "progress.sqlite3" -o "corrected-progress.sqlite3"
```

If you accept reported learning resets, pass `-a` / `--accept-learning-resets`.
For a split or merged entry, see the
[mapping example](docs/annotation-format.md#correct-an-installed-index).
Start the reader with the corrected index and copied progress after the
command succeeds.

## Troubleshooting

- **Library is empty or shows unmatched files.** Check that both the EPUB and
  its compiled index are directly in the selected folder. A response ZIP is
  the input to `ingest`. Use the exact EPUB that was prepared.
- **Practice is missing.** Check that you started `serve` with a complete
  SQLite index. The `preview` command opens an unfinished draft.
- **No words are available to practise.** Save a translation, switch to
  **All words except Known**, or expand **Scope** to **Whole book**.
- **The book or its study data is unavailable.** Run
  `python -m epub_vocab validate -b "book.epub" -i "book.sqlite3"`
  to check the pair. Close any other server using the same progress file.
  When progress belongs to an older index, see the correction workflow above.
- **Need a command's options?** Use `python -m epub_vocab COMMAND --help`.
  All Python commands provide `-v` / `--verbose` and `-d` / `--debug`.

### See what the server is doing

```sh
python -m epub_vocab serve --library "private/" --verbose
python -m epub_vocab serve --library "private/" --debug
```

**Verbose** reports each major phase, counts, elapsed time, and a periodic
update during slow steps. The library can be ready while a book still needs
its first validation. When you select a book, look for EPUB extraction,
SQLite integrity and checksum checks, and progress database setup.

**Debug** includes verbose output and adds finer steps, counts of rows checked,
request timing, and CLI tracebacks. If another request is already opening the
study, the log identifies the wait. A `Still running` line reports elapsed time
in that phase. The URL or JSON result stays on stdout. Diagnostics go to stderr,
which can be saved with `2> server.log`. CLI failures and the progress-database
notice can include local file paths.

See [development and tests](DEVELOPMENT.md) and the
[acceptance checklist](docs/acceptance.md) for verification details.
