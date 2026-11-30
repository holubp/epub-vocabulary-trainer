# Repository guidance

## Current state

This repository implements a Python 3.11+ localhost EPUB vocabulary trainer
with a plain JavaScript frontend. See `README.md` for user workflows,
`DEVELOPMENT.md` for tests and code boundaries, and `docs/acceptance.md`
for native browser and platform checks.

## Starting work

- Read the user's request and inspect the current files and Git state first.
- Preserve unrelated changes and local artifacts; stage only task-related files.
- Clarify unresolved product behavior before choosing a stack or implementing
  features. Follow applicable skills and approved plans.
- Respect read-only requests and approval boundaries. Do not install packages,
  change account or machine configuration, publish, or perform destructive work
  without authorization.

## Implementation and completion

- Keep changes scoped to the request and persist through integration and repairs.
- For multi-step, long, or risky work, maintain one compact ledger with
  requirements, decisions, changed paths, verification evidence, and next steps.
- Add meaningful tests as behavior is introduced. Run targeted checks and the
  project's required integration checks once those commands exist.
- Inspect the entire task delta before declaring completion. Report what was
  verified and any remaining blockers; distinguish local checks from deployment
  and device or browser validation.
- When listing corrected vocabulary, verify the replacement against its
  current occurrence in the requested scope. Keep the results limited to
  entries saved for practice.
- Keep index verification records separate from book files and progress.
  Invalidate prior records when validation rules change, and exercise both
  serving entry points when changing verification behavior.
- Add setup, run, and test commands to `README.md` when the project acquires them.
  Keep this file aligned with the actual repository rather than invented commands.
- Keep real EPUBs, annotations, indexes, learner progress and derived evidence
  under ignored `private/`. Use authored fixtures in the tracked test suite.
- Check that library discovery only chooses candidates. Opening a book must
  still validate the exact index. Keep browser requests scoped to each book and
  preserve active practice when another tab opens a compatible revision.
- Check that both indexed vocabulary scopes list only entries marked
  To practise, and that hidden answers are excluded from the list search.
- Keep punctuation grouping in the browser presentation. Preserve the
  original surface IDs, reading offsets, and paragraph boundaries.
- Review all linked occurrences before promoting a shared grammatical
  sense. Verify both new exercise directions and the progress reconciliation
  report before recommending the replacement index.

## Delegation

- Keep trivial or tightly coupled work inline; normally use zero or one child.
- When delegating, explicitly pin a supported model and reasoning effort, provide
  bounded context and checks, and keep integration responsibility in the controller.
- Use only one writer per worktree. Reviewers must not edit the work they assess.
- Follow the user's model-routing instructions. Substantial work normally needs
  one independent completion audit; reuse an equivalent qualifying review.

## Git in this environment

Android shared storage may trigger Git's ownership check. If this repository has
been confirmed as the intended workspace, use a command-scoped exception:

```sh
git -c safe.directory=/storage/emulated/0/GitHub/epub-vocabulary-trainer status
```

Do not change global Git configuration merely to inspect this repository.
