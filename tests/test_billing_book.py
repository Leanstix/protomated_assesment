from concurrent.futures import ThreadPoolExecutor
from copy import copy
from datetime import date
from decimal import Decimal
from threading import Barrier

import pytest

from billing import BillingBook, BillingType, Invoice, InvoiceStatus, Matter, TimeEntry


def make_entry(matter_id="hourly"):
    return TimeEntry(matter_id, "Example Worker", "partner", date(2026, 11, 28), 60, "Review")


@pytest.fixture
def book():
    book = BillingBook()
    book.register_matter(Matter("hourly"))
    book.register_matter(Matter("flat", BillingType.FLAT_FEE, flat_fee="200"))
    return book


def test_book_checks_registration_matter_and_ownership(book):
    with pytest.raises(ValueError, match="unknown matter"):
        book.create_draft("missing")
    with pytest.raises(ValueError, match="unknown matter"):
        book.register_entry(make_entry("missing"))
    with pytest.raises(ValueError, match="matter already registered"):
        book.register_matter(Matter("hourly", BillingType.FLAT_FEE, flat_fee="300"))

    entry = make_entry("flat")
    draft = book.create_draft("hourly")
    with pytest.raises(ValueError, match="unknown time entry"):
        book.add_entry(draft, entry.id)
    book.register_entry(entry)
    with pytest.raises(ValueError, match="time entry already registered"):
        book.register_entry(copy(entry))
    with pytest.raises(ValueError, match="different matter"):
        book.add_entry(draft, entry.id)
    with pytest.raises(ValueError, match="does not belong"):
        book.add_entry(Invoice(Matter("flat")), entry.id)
    assert draft.entries == ()


def test_drafts_reserve_entries_until_removed_or_discarded(book):
    entry, identical_work = make_entry(), make_entry()
    book.register_entry(entry)
    book.register_entry(identical_work)
    first, second = book.create_draft("hourly"), book.create_draft("hourly")
    book.add_entry(first, entry.id)
    book.add_entry(second, identical_work.id)

    with pytest.raises(ValueError, match="already contains"):
        book.add_entry(first, entry.id)
    with pytest.raises(ValueError, match="another active invoice"):
        book.add_entry(second, entry.id)
    assert second.entries == (identical_work,)

    book.remove_entry(first, entry.id)
    book.add_entry(second, entry.id)
    book.set_discount(second, 25)
    assert second.amounts.total == Decimal("600.00")
    book.discard(second)
    book.add_entry(first, entry.id)
    assert second.status is InvoiceStatus.DISCARDED
    assert first.entries == (entry,)


def test_flat_fee_matter_can_have_only_one_active_draft(book):
    first = book.create_draft("flat")
    with pytest.raises(ValueError, match="already has an active invoice"):
        book.create_draft("flat")

    book.discard(first)
    second = book.create_draft("flat")
    assert second.status is InvoiceStatus.DRAFT


def test_concurrent_drafts_cannot_reserve_the_same_entry(book):
    entry = make_entry()
    book.register_entry(entry)
    drafts = (book.create_draft("hourly"), book.create_draft("hourly"))
    ready = Barrier(2, timeout=5)

    def reserve(draft):
        ready.wait()
        try:
            book.add_entry(draft, entry.id)
        except ValueError as error:
            assert "another active invoice" in str(error)

    with ThreadPoolExecutor(max_workers=2) as executor:
        list(executor.map(reserve, drafts))

    assert sorted(len(draft.entries) for draft in drafts) == [0, 1]
