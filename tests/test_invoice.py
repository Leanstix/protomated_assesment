from copy import copy
from datetime import date
from decimal import Decimal

import pytest

from billing import BillingType, Invoice, InvoiceStatus, Matter, Role, TimeEntry


def make_entry(matter_id="matter-1"):
    return TimeEntry(matter_id, "Example Worker", Role.PARTNER, date(2026, 11, 28), 60, "Review")


def test_invoice_drafts_keep_separate_entries_and_expose_a_read_only_collection():
    matter = Matter("matter-1")
    first, second = Invoice(matter), Invoice(matter)
    entry = make_entry()

    first._add_entry(entry)
    earlier_entries = first.entries
    first._remove_entry(entry.id)

    assert earlier_entries == (entry,)
    assert first.entries == second.entries == ()
    first._add_entry(entry)
    assert second.entries == ()
    with pytest.raises(AttributeError):
        first.entries = ()


def test_invoice_draft_checks_entry_identity_and_matter_before_attachment():
    invoice = Invoice(Matter("matter-1"))
    first, identical_work = make_entry(), make_entry()
    invoice._add_entry(first)

    with pytest.raises(ValueError, match="already contains"):
        invoice._add_entry(copy(first))
    with pytest.raises(ValueError, match="different matter"):
        invoice._add_entry(make_entry("matter-2"))
    with pytest.raises(ValueError, match="does not contain"):
        invoice._remove_entry(identical_work.id)
    assert invoice.entries == (first,)

    invoice._add_entry(identical_work)
    assert invoice.entries == (first, identical_work)
    assert invoice.amounts.total == Decimal("800.00")


def test_invoice_draft_amounts_reflect_current_rates_and_validated_discount_changes():
    matter = Matter("matter-1")
    invoice = Invoice(matter, discount_percent=10)
    invoice._add_entry(make_entry())
    assert invoice.amounts.total == Decimal("360.00")

    matter.set_rate_override(Role.PARTNER, "500")
    invoice._set_discount(20)
    assert invoice.amounts.subtotal == Decimal("500.00")
    assert invoice.amounts.total == Decimal("400.00")

    with pytest.raises(ValueError, match="discount percent"):
        invoice._set_discount(101)
    assert invoice.discount_percent == Decimal(20)


def test_finalization_and_void_preserve_issued_entries_number_and_amounts():
    matter = Matter("matter-1")
    invoice = Invoice(matter, discount_percent=10)
    entry = make_entry()
    invoice._add_entry(entry)
    assert invoice.status is InvoiceStatus.DRAFT
    assert invoice.number is None

    invoice._finalize("INV-2026-0001")
    assert invoice.status is InvoiceStatus.FINALIZED
    assert invoice.amounts.total == Decimal("360.00")

    matter.set_rate_override(Role.PARTNER, "500")
    assert invoice.amounts.line_amounts == (Decimal("400.00"),)
    assert invoice.amounts.subtotal == Decimal("400.00")
    assert invoice.amounts.discount_amount == Decimal("40.00")
    assert invoice.amounts.total == Decimal("360.00")

    invoice._void()
    matter.set_rate_override(Role.PARTNER, "600")
    assert invoice.status is InvoiceStatus.VOIDED
    assert invoice.number == "INV-2026-0001"
    assert invoice.entries == (entry,)
    assert invoice.amounts.total == Decimal("360.00")
    with pytest.raises(ValueError, match="only finalized"):
        invoice._void()


@pytest.mark.parametrize("voided", [False, True], ids=["finalized", "voided"])
def test_issued_invoice_rejects_all_draft_changes(voided):
    invoice = Invoice(Matter("matter-1"))
    entry = make_entry()
    invoice._add_entry(entry)
    invoice._finalize("INV-2026-0001")
    if voided:
        invoice._void()

    operations = (
        (invoice._add_entry, make_entry()),
        (invoice._remove_entry, entry.id),
        (invoice._set_discount, 50),
        (invoice._finalize, "INV-2026-0002"),
    )
    for operation, argument in operations:
        with pytest.raises(ValueError, match="only draft"):
            operation(argument)
    with pytest.raises(ValueError, match="only draft"):
        invoice._discard()

    assert invoice.entries == (entry,)
    assert invoice.number == "INV-2026-0001"
    assert invoice.amounts.total == Decimal("400.00")


def test_empty_hourly_invoice_cannot_finalize_but_can_be_corrected_and_retried():
    invoice = Invoice(Matter("matter-1"))
    with pytest.raises(ValueError, match="at least one time entry"):
        invoice._finalize("INV-2026-0001")
    assert invoice.status is InvoiceStatus.DRAFT
    assert invoice.number is None

    invoice._add_entry(make_entry())
    invoice._finalize("INV-2026-0001")
    assert invoice.amounts.total == Decimal("400.00")


def test_pricing_failure_leaves_the_invoice_unchanged_and_retryable(monkeypatch):
    matter = Matter("matter-1")
    invoice = Invoice(matter)
    entry = make_entry()
    invoice._add_entry(entry)

    def fail_to_price(_entry):
        raise ArithmeticError("pricing failed")

    with monkeypatch.context() as patch:
        patch.setattr(matter, "hourly_charge", fail_to_price)
        with pytest.raises(ArithmeticError, match="pricing failed"):
            invoice._finalize("INV-2026-0001")

    assert invoice.status is InvoiceStatus.DRAFT
    assert invoice.number is None
    assert invoice.entries == (entry,)
    invoice._finalize("INV-2026-0001")
    assert invoice.amounts.total == Decimal("400.00")


def test_flat_fee_invoice_can_finalize_before_time_is_recorded():
    matter = Matter("matter-1", BillingType.FLAT_FEE, flat_fee="200")
    invoice = Invoice(matter, discount_percent=25)

    invoice._finalize("INV-2026-0001")

    assert invoice.status is InvoiceStatus.FINALIZED
    assert invoice.entries == ()
    assert invoice.amounts.total == Decimal("150.00")


def test_discard_is_terminal_and_leaves_the_draft_unnumbered():
    invoice = Invoice(Matter("matter-1"))
    invoice._add_entry(make_entry())
    with pytest.raises(ValueError, match="only finalized"):
        invoice._void()

    invoice._discard()

    assert invoice.status is InvoiceStatus.DISCARDED
    assert invoice.number is None
    with pytest.raises(ValueError, match="only draft"):
        invoice._finalize("INV-2026-0001")
