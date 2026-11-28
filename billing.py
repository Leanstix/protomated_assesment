from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from uuid import UUID, uuid4


class Role(str, Enum):
    PARTNER = "partner"
    ASSOCIATE = "associate"
    PARALEGAL = "paralegal"


@dataclass(frozen=True, slots=True)
class TimeEntry:
    matter_id: str
    worker_name: str
    role: Role | str
    work_date: date
    minutes: int
    description: str
    id: UUID = field(default_factory=uuid4, init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.matter_id, str) or not self.matter_id.strip():
            raise ValueError("matter_id must be a nonblank string")
        if not isinstance(self.worker_name, str) or not self.worker_name.strip():
            raise ValueError("worker_name must be a nonblank string")
        if not isinstance(self.role, str):
            raise ValueError("role must be partner, associate, or paralegal")
        try:
            role = Role(self.role)
        except ValueError as error:
            raise ValueError(f"unsupported role: {self.role!r}") from error
        if type(self.work_date) is not date:
            raise ValueError("work_date must be a calendar date")
        if type(self.minutes) is not int or self.minutes <= 0:
            raise ValueError("minutes must be a positive integer")
        if not isinstance(self.description, str) or not self.description.strip():
            raise ValueError("description must be a nonblank string")
        if len(self.description) > 200:
            raise ValueError("description must be at most 200 characters")
        object.__setattr__(self, "role", role)

    @property
    def billable_tenths(self) -> int:
        return (self.minutes + 5) // 6
