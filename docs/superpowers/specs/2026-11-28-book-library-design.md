# Book library and overview

Status — approved.

## Approaches

- Start the server with a folder of prepared books and discover the EPUB and
  index pairs. This is the user's choice. Switching books happens in the
  browser, while the folder remains a command-line setting.
- Configure each EPUB and index explicitly. This gives precise control over
  which revision opens and requires adding each book by hand.

## Proposed behavior

`python -m epub_vocab serve --library /path/to/books` (short form `-l`) opens
a Library page. The existing `serve -b BOOK -i INDEX` command still opens a
single book. Both modes go to the book overview when a book is first opened.

The Library scans the chosen directory for EPUBs and supported SQLite indexes.
It matches indexes to EPUBs by the EPUB fingerprint stored in the index, so
filenames can differ. Opening a pair runs the normal index validation. If the
same EPUB has several prepared language pairs or revisions, the Library shows
which one each choice opens. It reports unmatched files without making them
readable through the app. The initial scan covers the specified directory.

The overview offers **Continue reading**, **Practise whole book**, and
**Vocabulary A–Z**. Whole-book practice opens the existing setup with **Whole
book** selected. The vocabulary list sorts by source-language headword with
locale-aware collation. It still displays noun articles, so *das Bein* sorts
under **B**. Search, chapter scope and word or phrase selection remain available.
A persistent navigation control opens **Book overview** from any chapter.

Each tab has a book-specific address. Lookups, trainer requests and saved
positions stay bound to that book and language pair, including when a second
tab opens another book. The server remains on localhost, uses the existing
private progress rules, and serves only validated book content and packaged
assets. Local filesystem paths stay out of browser-facing book identifiers.

## Acceptance

Use two authored EPUBs in a folder, with at least one index whose name differs
from its EPUB. Verify pairing, invalid-index handling, switching between books,
direct chapter links, whole-book practice, headword sorting and progress
isolation across tabs and restarts. Also verify the existing single-book CLI.
