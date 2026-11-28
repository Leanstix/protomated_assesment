from dataclasses import FrozenInstanceError
from datetime import date, datetime

import pytest

from billing import Role, TimeEntry


@pytest.fixture
def entry_data():
    return {
        "matter_id": "matter-1",
        "worker_name": "Example Worker",
        "role": "partner",
        "work_date": date(2026, 11, 28),
        "minutes": 6,
        "description": "Review fictional case notes",
    }


@pytest.mark.parametrize(
    ("minutes", "tenths"),
    [(1, 1), (5, 1), (6, 1), (7, 2), (12, 2), (13, 3), (60, 10), (61, 11)],
)
def test_rounds_each_entry_up_to_the_next_tenth(entry_data, minutes, tenths):
    entry_data["minutes"] = minutes
    assert TimeEntry(**entry_data).billable_tenths == tenths


@pytest.mark.parametrize(
    ("field", "invalid", "message"),
    [
        ("matter_id", " ", "matter_id"),
        ("worker_name", "\t", "worker_name"),
        ("role", "intern", "unsupported role"),
        ("role", None, "role"),
        ("work_date", "2026-11-28", "work_date"),
        ("work_date", datetime(2026, 11, 28), "work_date"),
        ("minutes", 0, "minutes"),
        ("minutes", -1, "minutes"),
        ("minutes", 6.0, "minutes"),
        ("minutes", True, "minutes"),
        ("description", "", "description"),
        ("description", " \t", "description"),
        ("description", "x" * 201, "at most 200"),
    ],
)
def test_invalid_entries_raise_clear_errors(entry_data, field, invalid, message):
    entry_data[field] = invalid
    with pytest.raises(ValueError, match=message):
        TimeEntry(**entry_data)


def test_accepts_a_200_character_description_and_normalizes_role(entry_data):
    entry_data["description"] = "x" * 200
    entry = TimeEntry(**entry_data)
    assert entry.description == entry_data["description"]
    assert entry.role is Role.PARTNER


def test_identical_work_records_have_distinct_ids_and_are_immutable(entry_data):
    entry = TimeEntry(**entry_data)
    assert entry.id != TimeEntry(**entry_data).id
    with pytest.raises(FrozenInstanceError):
        entry.minutes = 60
