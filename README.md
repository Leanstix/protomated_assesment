# Harbor & Finch · Time and Billing

A small, in-memory Python billing module for the Protomated assessment. Python 3.10 or later is required. `pytest` is the only test dependency.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install pytest
python -m pytest -q
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1`.

## Design

`TimeEntry` validates and stores immutable work records, each with its own ID. `Matter` owns the billing type, fee, and role-rate overrides. `InvoiceAmounts` calculates a monetary breakdown. `Invoice` controls its lifecycle and keeps a read-only snapshot of issued entries and amounts. Use `BillingBook` to register matters and entries, create drafts, and make changes. It owns rules that span invoices, including reservations and yearly numbering.

## Decisions where the brief leaves room

- **Rounding.** Round each entry up to six-minute increments, then round each hourly charge half-up to cents. Sum those lines. Apply the discount and round the total half-up. Derive the displayed discount from subtotal minus total. Monetary inputs accept `Decimal`, integer, or decimal string.
- **Eligibility.** Draft and finalized invoices both reserve their entries. Removal, discard, and void release the reservation. Duplicate checks use entry IDs, so separately recorded sessions with identical details can both be billed.
- **Flat fees.** A matter can have one active flat-fee invoice. Discounts apply to the fixed fee, and time entries document the work. Flat-fee invoices can be issued before time is logged. Hourly invoices need an entry.
- **History and numbering.** A draft reflects current rates, and finalization freezes what was issued. The number is assigned on successful finalization using the billing timezone, which defaults to UTC. One sequence runs per year across the book. Voided numbers are retained.

With more time, I would persist invoice snapshots, reservations, and sequence allocation in a single database transaction so the rules hold across restarts and multiple processes.

[Part 2 code review and reproduction](CODE_REVIEW.md) · [AI log](AI_LOG.md)
