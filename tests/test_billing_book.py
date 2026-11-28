from concurrent.futures import ThreadPoolExecutor
from copy import copy
from datetime import date, datetime, timedelta, timezone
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


def test_finalized_entry_is_reserved_and_void_releases_it_without_reusing_number():
    book = BillingBook(clock=lambda: datetime(2026, 11, 28, tzinfo=timezone.utc))
    matter = Matter("hourly")
    book.register_matter(matter)
    entry = make_entry()
    book.register_entry(entry)
    issued, replacement = book.create_draft("hourly"), book.create_draft("hourly")
    book.add_entry(issued, entry.id)
    assert book.finalize(issued) == "INV-2026-0001"

    with pytest.raises(ValueError, match="another active invoice"):
        book.add_entry(replacement, entry.id)
    with pytest.raises(ValueError, match="only draft"):
        book.remove_entry(issued, entry.id)

    matter.set_rate_override("partner", "500")
    book.void(issued)
    book.add_entry(replacement, entry.id)
    assert book.finalize(replacement) == "INV-2026-0002"
    assert issued.status is InvoiceStatus.VOIDED
    assert issued.number == "INV-2026-0001"
    assert issued.entries == (entry,)
    assert issued.amounts.total == Decimal("400.00")
    assert replacement.amounts.total == Decimal("500.00")


@pytest.mark.parametrize("edit", ["add", "remove"])
def test_copy_of_draft_cannot_change_issued_entries_or_reservations(book, edit):
    original_entry, extra_entry = make_entry(), make_entry()
    for entry in (original_entry, extra_entry):
        book.register_entry(entry)
    issued = book.create_draft("hourly")
    book.add_entry(issued, original_entry.id)
    copied_draft = copy(issued)
    number = book.finalize(issued)

    if edit == "add":
        copied_draft._add_entry(extra_entry)
        assert copied_draft.entries == (original_entry, extra_entry)
    else:
        copied_draft._remove_entry(original_entry.id)
        assert copied_draft.entries == ()

    assert issued.entries == (original_entry,)
    assert issued.amounts.line_amounts == (Decimal("400.00"),)
    assert issued.amounts.total == Decimal("400.00")
    replacement = book.create_draft("hourly")
    with pytest.raises(ValueError, match="another active invoice"):
        book.add_entry(replacement, original_entry.id)
    book.add_entry(replacement, extra_entry.id)

    book.void(issued)
    book.remove_entry(replacement, extra_entry.id)
    book.add_entry(replacement, original_entry.id)
    assert book.finalize(replacement) != number
    assert replacement.amounts.total == Decimal("400.00")
    assert issued.entries == (original_entry,)
    assert issued.amounts.total == Decimal("400.00")


def test_finalized_flat_fee_blocks_another_charge_until_voided(book):
    first = book.create_draft("flat")
    book.finalize(first)
    with pytest.raises(ValueError, match="already has an active invoice"):
        book.create_draft("flat")

    book.void(first)
    second = book.create_draft("flat")
    assert book.finalize(second) != first.number
    assert second.amounts.total == Decimal("200.00")


def test_numbers_follow_finalization_year_in_the_billing_timezone():
    now = datetime(2026, 12, 31, 22, 59, tzinfo=timezone.utc)
    book = BillingBook(
        clock=lambda: now,
        billing_timezone=timezone(timedelta(hours=1)),
    )
    for matter_id in ("before", "after", "third"):
        book.register_matter(Matter(matter_id, BillingType.FLAT_FEE, flat_fee="200"))

    before = book.create_draft("before")
    after = book.create_draft("after")
    assert book.finalize(before) == "INV-2026-0001"
    now += timedelta(minutes=1)
    assert book.finalize(after) == "INV-2027-0001"
    assert book.finalize(book.create_draft("third")) == "INV-2027-0002"


def test_failed_finalization_does_not_consume_a_sequence_number():
    now = datetime(2026, 11, 28)
    book = BillingBook(clock=lambda: now)
    book.register_matter(Matter("hourly"))
    draft = book.create_draft("hourly")

    with pytest.raises(ValueError, match="timezone-aware"):
        book.finalize(draft)
    now = now.replace(tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="at least one time entry"):
        book.finalize(draft)
    assert draft.status is InvoiceStatus.DRAFT
    assert draft.number is None

    entry = make_entry()
    book.register_entry(entry)
    book.add_entry(draft, entry.id)
    assert book.finalize(draft) == "INV-2026-0001"


def test_billing_timezone_cannot_fall_back_to_the_system_timezone():
    with pytest.raises(ValueError, match="explicit timezone"):
        BillingBook(billing_timezone=None)


def test_concurrent_finalizations_get_distinct_numbers():
    book = BillingBook(clock=lambda: datetime(2026, 11, 28, tzinfo=timezone.utc))
    matter_ids = ("one", "two")
    for matter_id in matter_ids:
        book.register_matter(Matter(matter_id, BillingType.FLAT_FEE, flat_fee="200"))
    drafts = tuple(book.create_draft(matter_id) for matter_id in matter_ids)
    ready = Barrier(2, timeout=5)

    def finalize(draft):
        ready.wait()
        return book.finalize(draft)

    with ThreadPoolExecutor(max_workers=2) as executor:
        numbers = set(executor.map(finalize, drafts))

    assert numbers == {"INV-2026-0001", "INV-2026-0002"}
