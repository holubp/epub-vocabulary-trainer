# Prepare this EPUB for the vocabulary trainer

Complete the whole book in this Codex job. Work from the frozen source in
`source/` and write the short records described in `contracts/FORMAT.md`.
Choose each contextual meaning and form, including articles and function
words. Python handles coordinates, repeated derived values and both practice
directions. Do not use an external API or send source data elsewhere.

1. Copy `draft-template/` to a working directory. Complete `profiles.json`
   for each applicable language and record model settings in
   `provenance.json` only when observed.
2. Build or extend the shared dictionary and sense files. One grammar record
   can be reused by multiple senses and occurrences. Assign opaque IDs and
   preserve them as you work through more paragraphs.
3. Link occurrences and phrase meanings, correcting the shared registry
   where context changes the analysis. Use `python task.py next -w work -k 5`
   to choose unprocessed paragraphs with neighboring text. For a German
   paragraph, accept the prepared segmentation by adding its block ID to
   `candidate-blocks.jsonl`, or provide custom ranges in `surfaces.jsonl`.
   Use custom ranges for other languages. Add a review record for each
   paragraph after checking it for phrases, including paragraphs with none.
4. Add one practice intent per trainable entry. Choose a source context that
   disambiguates the answer, provide the agreeing articles and modifiers
   to mask, and give short cues when useful. Explain a lookup-only entry
   without manufacturing a translation or answer. Use its related phrase
   where that phrase has a useful practice target.
5. Check your progress with `python task.py status -w work`. Repeat inside
   this job until every paragraph is covered. Then run
   `python task.py assemble -w work -o response.zip`. Repair any reported
   issues and re-run. Check the finished response with
   `python task.py validate -r response.zip`. Return the ZIP and the review
   you've made of its linguistic choices. Keep all files private.

Each command has `-h` / `--help`, `-v` / `--verbose` and `-d` / `--debug`.
If the job stops early, preserve the work folder and report exactly what
remains. A checkpoint cannot be imported as a finished book.
