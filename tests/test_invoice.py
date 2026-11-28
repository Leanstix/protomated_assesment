from copy import copy
from datetime import date
from decimal import Decimal

import pytest

from billing import Invoice, Matter, Role, TimeEntry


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
