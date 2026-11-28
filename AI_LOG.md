# AI usage log

ChatGPT helped review the brief, propose the class boundaries, implement the code and pytest cases in small commits, reproduce defects, and draft the submission materials. The candidate reviewed milestones and raised the duplicate-entry and shallow-copy cases. The runs listed below are from the implementation workspace.

## Prompts and uses

| Step | Prompt excerpt or follow-up |
|---|---|
| Plan and review | “Start by analysing the requirements, identifying ambiguities, proposing the domain models, defining class responsibilities and establishing the architectural approach.” |
| Implement and verify | “Commence implementation” after the design review, followed by milestone approvals. The initial request required Python, OOP, pytest, actual test execution, and micro-commits. |
| Challenge entry identity | “Also, and what I now need you to do is try to reproduce this behavior using the current implementation before making any modification.” The prompt also asked for uniqueness by entry ID and a review of historical amounts after a rate change. |
| Challenge finalization | “If I subsequently add or remove an entry from the copied invoice, wouldn't that also affect the original invoice since they're both referencing the same dictionary?” The request also required a regression test and a full suite run. |
| Prepare submission | “Alright, go on to prepare the submission materials” |

## Raw AI output from the pricing milestone

> **Verification:** All 32 pricing tests passed, and the full suite passed all 55 tests after syncing with GitHub. The half-cent regression test confirms that a `0.0125%` discount on `$40.00` yields `$40.00`, correcting the supplied snippet’s `$39.99` result.
>
> I’m pausing for your review. Invoice lifecycle and finalized snapshots are next.

The tests cited there passed, but the milestone missed duplicate entry IDs at the calculator boundary. The later regression demonstrated the gap directly.

| Decision | What happened and why |
|---|---|
| Kept | Integer six-minute increments, `Decimal` for money, and an injectable clock. They make rounding and year rollover testable without relying on the environment. |
| Changed | The first calculator charged the same 60-minute entry twice and returned `$800.00`. Three new rejection cases failed before the fix. The calculator now checks entry IDs, and separately recorded identical work still bills normally. [Duplicate-ID correction](https://github.com/Leanstix/protomated_assesment/commit/7fea372) |
| Dropped | An amounts-only snapshot left issued membership tied to the mutable draft dictionary. Two regression cases failed when a shallow copy added or removed an entry. Issuance now saves detached entries and calculates from that same snapshot. [Snapshot correction](https://github.com/Leanstix/protomated_assesment/commit/b62b99a) |
| Added | Reservation tests cover release after void and verify rebilling under a new invoice number. A rate-change test checks that the old invoice keeps its original amount. |

The full suite passed **82 tests** on the published implementation. The duplicate and shallow-copy cases came from the candidate's review. Both were run against the affected revision before the fix.
