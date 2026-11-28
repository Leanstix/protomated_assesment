# Part 2 · Review of the supplied Python implementation

I ranked the defects by their likely impact on the firm's clients and billing records. [Assessment brief and supplied code](https://viz.li/prt-role-jr-engineer-access)

| Rank | Defect and impact | Correction |
|---|---|---|
| 1 | `entries` is a mutable class attribute. Adding work to one invoice changes every invoice, which can expose another client's work and charge for it. | Allocate a separate collection per invoice and expose a read-only view. |
| 2 | An invoice has no matter of its own. It accepts entries from unrelated matters, even after the class-level list is fixed. | Bind the invoice to one matter and validate it on attachment. |
| 3 | An entry can be appended repeatedly and attached to several invoices. The same work can be billed twice. | Reject duplicate entry IDs within an invoice and across active invoices. |
| 4 | There is no finalization, locked snapshot, or void operation. Public attributes allow a bill to change after issue, and there is no controlled way to rebill the work. | Define lifecycle transitions, freeze issued entries and amounts, and release reservations on void. |
| 5 | A global rate lookup ignores matter-specific overrides and flat fees. The bill can contradict the firm's fee agreement. | Resolve hourly prices from the matter and use the agreed fee as a flat-fee subtotal. |
| 6 | Time is rounded to the nearest tenth. A one-minute entry disappears and a seven-minute entry is charged as six. | Use ceiling division in six-minute increments for each entry. |
| 7 | Discounts have no type or range check. A rate above 100% makes the invoice negative, and a negative rate creates a surcharge. | Validate a finite percentage in the inclusive 0–100 range. |
| 8 | Binary floats and built-in `round()` fail the required half-up cent rule. Even an exact half-cent can land a cent below the correct total. | Use `Decimal` and explicitly apply `ROUND_HALF_UP` at the chosen billing boundaries. |
| 9 | Minutes and descriptions go unchecked, and invalid roles fail during calculation with a `KeyError`. Worker names and work dates are missing. | Validate at entry creation and keep the worker and work date on the entry. |
| 10 | There is no invoice number or separately accessible subtotal. The firm cannot reliably reference an issued bill or see how a discount affected it. | Assign an invoice number on finalization and expose the subtotal and total. |

## Reproduction

Running the supplied code gave the following results. The isolated probe below reproduces the same behaviors with no dependencies. Paste it into `python` or save it as a `.py` file and run it.

```python
class InvoiceProbe:
    charges = []

    def total(self):
        return sum(self.charges)


first, second = InvoiceProbe(), InvoiceProbe()
first.charges.append(40.0)
print(f"Untouched invoice: {second.total():.2f}")
print(f"One partner minute: {400 * round(1 / 60, 1):.2f}")
print(f"Half-cent discounted total: {round(40 - 0.0125 / 100 * 40, 2):.2f}")
```

| Case | Observed | Expected |
|---|---:|---:|
| Untouched invoice | `$40.00` | `$0.00` |
| One partner minute | `$0.00` | `$40.00` |
| `0.0125%` off `$40.00` | `$39.99` | `$40.00` |

The snippet appears to have treated billing as a formula. Its short happy path hides invoice ownership, lifecycle rules, and the distinction between rounding time and rounding money. I would first ask for a list of invariants and ambiguous rules. Then I would ask for executable examples with hand-calculated expectations, starting with two invoices, one minute, and an exact half-cent tie.
