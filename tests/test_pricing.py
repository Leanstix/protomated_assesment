from copy import copy
from datetime import date
from decimal import Decimal, localcontext

import pytest

from billing import BillingType, InvoiceAmounts, Matter, Role, TimeEntry


def make_entry(matter_id="matter-1", role=Role.PARTNER, minutes=6):
    return TimeEntry(matter_id, "Example Worker", role, date(2026, 11, 28), minutes, "Review")


@pytest.mark.parametrize(
    ("role", "expected"),
    [(Role.PARTNER, "40.00"), (Role.ASSOCIATE, "25.00"), (Role.PARALEGAL, "12.00")],
)
def test_hourly_charge_uses_default_rate_for_each_role(role, expected):
    assert Matter("matter-1").hourly_charge(make_entry(role=role)) == Decimal(expected)


def test_matter_overrides_are_role_specific_and_allow_a_zero_rate():
    matter = Matter("matter-1")
    other = Matter("matter-2")
    matter.set_rate_override("partner", "123.45")
    assert matter.effective_hourly_rate(Role.PARTNER) == Decimal("123.45")
    assert matter.effective_hourly_rate(Role.ASSOCIATE) == Decimal("250")
    assert other.effective_hourly_rate(Role.PARTNER) == Decimal("400")

    matter.set_rate_override("partner", 0)
    assert matter.hourly_charge(make_entry()) == Decimal("0.00")


def test_hourly_charge_rounds_the_line_half_up_even_with_low_decimal_context_precision():
    matter = Matter("matter-1")
    matter.set_rate_override(Role.PARTNER, "123.45")
    with localcontext() as context:
        context.prec = 2
        assert matter.hourly_charge(make_entry()) == Decimal("12.35")
        assert matter.hourly_charge(make_entry(minutes=7)) == Decimal("24.69")


@pytest.mark.parametrize("invalid", [True, 0.1, "invalid", "NaN", "sNaN", "Infinity", "-0.01"])
def test_invalid_rate_leaves_the_previous_override_intact(invalid):
    matter = Matter("matter-1")
    matter.set_rate_override(Role.PARTNER, "390")
    with pytest.raises(ValueError, match="hourly rate"):
        matter.set_rate_override(Role.PARTNER, invalid)
    assert matter.effective_hourly_rate(Role.PARTNER) == Decimal("390")


def test_flat_fee_is_rounded_half_up_and_has_no_hourly_charge():
    matter = Matter("matter-1", BillingType.FLAT_FEE, flat_fee="199.995")
    assert str(matter.flat_fee) == "200.00"
    with pytest.raises(ValueError, match="no hourly rate"):
        matter.hourly_charge(make_entry())
    with pytest.raises(ValueError, match="only available for hourly matters"):
        matter.set_rate_override(Role.PARTNER, "400")


@pytest.mark.parametrize(
    ("billing_type", "flat_fee"),
    [("hourly", "10"), ("flat_fee", None), ("flat_fee", "-1"), ("flat_fee", 1.5)],
)
def test_rejects_invalid_flat_fee_configuration(billing_type, flat_fee):
    with pytest.raises(ValueError, match="flat_fee"):
        Matter("matter-1", billing_type, flat_fee=flat_fee)


def test_rejects_an_hourly_charge_from_a_different_matter():
    with pytest.raises(ValueError, match="different matter"):
        Matter("matter-1").hourly_charge(make_entry(matter_id="matter-2"))


def test_hourly_amounts_reject_the_same_entry_twice():
    entry = make_entry(minutes=60)
    with pytest.raises(ValueError, match="duplicate time entry"):
        InvoiceAmounts.calculate(Matter("matter-1"), (entry, entry))


def test_hourly_amounts_reject_a_distinct_object_with_the_same_entry_id():
    entry = make_entry(minutes=60)
    duplicate = copy(entry)
    assert duplicate is not entry
    assert duplicate.id == entry.id

    with pytest.raises(ValueError, match="duplicate time entry"):
        InvoiceAmounts.calculate(Matter("matter-1"), (entry, make_entry(), duplicate))


def test_flat_fee_amounts_reject_duplicate_entries():
    matter = Matter("matter-1", BillingType.FLAT_FEE, flat_fee="200")
    entry = make_entry(minutes=60)
    with pytest.raises(ValueError, match="duplicate time entry"):
        InvoiceAmounts.calculate(matter, (entry, entry))


def test_hourly_amounts_accept_identical_work_with_distinct_entry_ids():
    first = make_entry(minutes=60)
    second = make_entry(minutes=60)
    assert first.id != second.id

    amounts = InvoiceAmounts.calculate(Matter("matter-1"), (first, second))

    assert amounts.line_amounts == (Decimal("400.00"), Decimal("400.00"))
    assert amounts.total == Decimal("800.00")


def test_discount_applies_to_the_sum_of_individually_rounded_lines():
    matter = Matter("matter-1")
    matter.set_rate_override(Role.PARTNER, "123.45")
    with localcontext() as context:
        context.prec = 2
        amounts = InvoiceAmounts.calculate(matter, (make_entry(), make_entry()), 50)
    assert amounts.line_amounts == (Decimal("12.35"), Decimal("12.35"))
    assert amounts.subtotal == Decimal("24.70")
    assert amounts.discount_amount == Decimal("12.35")
    assert amounts.total == Decimal("12.35")


def test_stored_amounts_keep_their_original_values_after_a_rate_override_changes():
    matter = Matter("matter-1")
    entries = (make_entry(minutes=60),)
    original = InvoiceAmounts.calculate(matter, entries, 10)

    matter.set_rate_override(Role.PARTNER, "500")
    recalculated = InvoiceAmounts.calculate(matter, entries, 10)

    assert original.line_amounts == (Decimal("400.00"),)
    assert original.subtotal == Decimal("400.00")
    assert original.discount_amount == Decimal("40.00")
    assert original.total == Decimal("360.00")
    assert recalculated.subtotal == Decimal("500.00")
    assert recalculated.total == Decimal("450.00")


@pytest.mark.parametrize(
    ("percent", "total", "discount"),
    [
        (0, "40.00", "0.00"),
        (100, "0.00", "40.00"),
        ("0.0125", "40.00", "0.00"),
        ("0.0375", "39.99", "0.01"),
    ],
)
def test_discount_bounds_and_fractional_cent_ties(percent, total, discount):
    amounts = InvoiceAmounts.calculate(Matter("matter-1"), (make_entry(),), percent)
    assert str(amounts.total) == total
    assert str(amounts.discount_amount) == discount


@pytest.mark.parametrize("invalid", ["100.0001", "-0.01", "NaN", "Infinity", 12.5, False])
def test_rejects_invalid_discounts(invalid):
    with pytest.raises(ValueError, match="discount percent"):
        InvoiceAmounts.calculate(Matter("matter-1"), (make_entry(),), invalid)


@pytest.mark.parametrize("entries", [(), (make_entry(minutes=600),)])
def test_flat_fee_discount_uses_fixed_fee_regardless_of_work_recorded(entries):
    matter = Matter("matter-1", BillingType.FLAT_FEE, flat_fee="200.05")
    amounts = InvoiceAmounts.calculate(matter, entries, 10)
    assert amounts.line_amounts == ()
    assert amounts.subtotal == Decimal("200.05")
    assert amounts.discount_amount == Decimal("20.00")
    assert amounts.total == Decimal("180.05")


def test_flat_fee_rejects_entries_from_a_different_matter():
    matter = Matter("matter-1", BillingType.FLAT_FEE, flat_fee="200")
    with pytest.raises(ValueError, match="different matter"):
        InvoiceAmounts.calculate(matter, (make_entry(matter_id="matter-2"),))
