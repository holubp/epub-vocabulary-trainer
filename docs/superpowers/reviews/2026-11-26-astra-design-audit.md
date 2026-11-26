# Astra design audit and correction record

Requested by the user: review with Astra high and correct design flaws.
Reviewer: astra_design_audit, requested `gpt-6-astra` / `high`; dispatch accepted.
Actual runtime routing metadata and allowance attribution were not exposed.
Scope: full design and requirement ledger against the conversation's approved
requirements. Reviewer is read-only; controller owns all corrections.

Final status: all initial findings and the final generic-target clarification
resolved. Astra's final verdict: "No blocking design findings remain."
Ready for implementation planning subject to overall user approval; this is not
product completion or runtime verification.

Baseline: `e752416339f632e452702e7eebfce91aab98f8e6`.
Baseline design SHA-256:
`2e9f860e93826d94c81891765e7977d246f0bfd3bd157475b0a637a8265e6b0a`.
Baseline ledger SHA-256:
`b1a7e18aaef634fa45ae24e7dd5bca6e08449b023859fa21e68a293cccfd71fe`.

Initial conclusion: not ready for implementation planning. Earlier builder
checks established that a plan could be drafted, not that the contracts were
correct. The following findings require correction and targeted re-review.
Line references below refer to the baseline design, not the revised file.

| ID | Severity | Baseline lines | Finding | State |
| --- | --- | --- | --- | --- |
| A01 | High | 164-169, 316-320, 381-385, 544-546, 589-601 | Ingest cannot promise safety for arbitrary external progress files; replacement and intentional identity changes have no complete resolution contract. | Resolved by Astra re-review |
| A02 | High | 164-166, 226, 481-501, 544-546 | Book/sense identity alone does not distinguish language pairs or changes to expected learning content. | Resolved by Astra re-review |
| A03 | High | 226-230, 494-506 | Generic cues can reveal the base-language answer, remain ambiguous, or fail to mask separately represented articles. | Resolved by Astra re-review |
| A04 | Medium | 192-209, 225-237, 362-365 | One-lexeme-per-primary-analysis representation does not account for contractions/clitics expressing several components. | Resolved by Astra re-review |
| A05 | Medium | 121-129, 180-209, 297-298, 663-669 | Pre-fixed word inventory and unspecified language strategies can reject non-pilot languages despite a multilingual promise. | Resolved by Astra re-review |
| A06 | Medium | 514-535 | Scheduling lacks consistent early/random/retry and concurrent-attempt transitions. | Resolved by Astra re-review |
| A07 | Medium | 463-467, 508-511, 547-548 | A queued/displayed card can outlive a Known selection and reverse or score against that selection. | Resolved by Astra re-review |
| A08 | Medium | 173-178, 187-188, 244-247, 449-457 | Navigation-derived chapter starts do not establish complete ownership for introductions, duplicate targets, or auxiliary text. | Resolved by Astra re-review |
| A09 | Additional | 549-551, 590 | A journal-mode choice does not prove filesystem locking; progress beside a shared-storage index is an unsafe unverified default. | Resolved by Astra re-review |
| A10 | Additional | 9-14 and ledger | Reconcile review claims and unresolved defaults in the ledger. | Resolved by Astra re-review |

Whole-book LLM feasibility remains unverified. Move its real novel-sized trial
to an early implementation gate; do not narrow the one-job requirement or
pretend a design edit supplies runtime evidence.

## Correction policies

The controller verified the findings against the user requirements and current
document, then corrected all ten items. None was dismissed as polish.

- A01/A02: immutable retained index generations; source/pair/lineage identity;
  direction-specific learning fingerprints; actual progress-file checks at
  serve; explicit stopped-server reconciliation into a new progress file.
  Content resets, split/merge mapping, and no guessed cross-lineage matches
  preserve history and existing usable combinations. Reset policy is proposed.
- A03: separate direction bundles and pre-answer/answer fields, explicit masks
  for articles/fused units/particles, visible-prompt collision validation, and
  linguistic review of unresolved semantic ambiguity.
- A04: immutable source surfaces, coverage groups, and component analyses allow
  fused and disconnected constructions. Component-save behaviour is proposed.
- A05: immutable canonical block/range inventory; LLM-supplied segmentation in
  the one-book job; optional data profiles with a general path for arbitrary
  language tags; reviewed no-space-language lookup acceptance fixture.
- A06/A07: one revision-checked result transition in all modes; explicit
  retry-ticket/no-due ordering and new/review interleaving; authoritative Known
  selection and stale-card cancellation in both request orderings.
- A08: separate navigation tree and complete source-owner partition, with
  front matter/parent introductions and supplementary/footnote study links.
- A09: private application-data progress defaults and real filesystem evidence;
  no assumption that shared-storage locking is fixed by journal selection.
- A10: ledger distinguishes historical builder reviews from the Astra audit,
  confirmed user choices from proposed policies, and design from product proof.

The real full-book feasibility trial is now an early implementation gate before
building the full feature set. No user requirement was waived. All newly
introduced policy defaults require overall design approval, and no product
implementation is authorized by this review alone.

## Sources used to check technical findings

- [Universal Dependencies format](https://universaldependencies.org/format.html):
  distinction between surface tokens and the lexical words they express.
- [Unicode UAX 29](https://unicode.org/reports/tr29/#Conformance): segmentation
  tailoring and the limits of default word boundaries.
- [EPUB spine](https://www.w3.org/TR/epub-33/#sec-spine-elem): primary/auxiliary
  reading order; our chapter ownership rules are application design decisions.
- [SQLite locking](https://www.sqlite.org/lockingv3.html#how_to_corrupt_your_database_files):
  correctness depends on working filesystem/OS locking.

## Verification and re-review

The first re-review checked the full tracked delta from the baseline, final
sections, ledger, and new audit record. Astra marked A01-A10 resolved and found
one bounded clarification: canonical targets must also cover ordinary function
words and languages without infinitives, and the general language inventory
must supply gender-response conventions without a built-in profile. The
controller clarified those rules and their acceptance tests. A focused final
check explicitly confirmed that correction and reported no blocking findings.

Controller documentation verification: `git diff --check`; ad hoc Python checks
of whitespace, conflict markers, Markdown fences, R01-R24 and A01-A10 coverage,
relative document references, unique CLI short/long aliases, and removal of
superseded one-analysis-per-token/shared-storage-default wording. Astra also
reported a clean `git diff --check` in its re-review.

Product implementation/tests have not started. Documentation checks and reviewer
clearance do not establish real LLM feasibility, native platform compatibility,
or linguistic correctness. The next gate is overall user approval, followed by
implementation planning with the early novel-sized LLM feasibility trial.
