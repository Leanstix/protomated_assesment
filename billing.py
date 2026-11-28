from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timezone, tzinfo
from decimal import Context, Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from enum import Enum
from threading import Lock
from types import MappingProxyType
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


DecimalInput = Decimal | int | str
CENT = Decimal("0.01")
DEFAULT_HOURLY_RATES = MappingProxyType(
    {
        Role.PARTNER: Decimal("400"),
        Role.ASSOCIATE: Decimal("250"),
        Role.PARALEGAL: Decimal("120"),
    }
)


def _nonnegative_decimal(value: DecimalInput, field_name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, str)):
        raise ValueError(f"{field_name} must be a decimal, integer, or decimal string")
    try:
        amount = Decimal(value)
    except InvalidOperation as error:
        raise ValueError(f"{field_name} must be a valid decimal") from error
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"{field_name} must be finite and nonnegative")
    return amount.copy_abs()


def _round_usd(amount: Decimal) -> Decimal:
    # Leave room for two decimal places and a carry into a new whole digit.
    context = Context(prec=max(3, amount.adjusted() + 4))
    return amount.quantize(CENT, rounding=ROUND_HALF_UP, context=context)


class BillingType(str, Enum):
    HOURLY = "hourly"
    FLAT_FEE = "flat_fee"


class Matter:
    def __init__(
        self,
        matter_id: str,
        billing_type: BillingType | str = BillingType.HOURLY,
        *,
        flat_fee: DecimalInput | None = None,
    ) -> None:
        if not isinstance(matter_id, str) or not matter_id.strip():
            raise ValueError("matter_id must be a nonblank string")
        self._id = matter_id
        self._billing_type = BillingType(billing_type)
        if self.billing_type is BillingType.FLAT_FEE:
            if flat_fee is None:
                raise ValueError("flat_fee is required for flat-fee matters")
            self._flat_fee = _round_usd(_nonnegative_decimal(flat_fee, "flat_fee"))
        elif flat_fee is not None:
            raise ValueError("flat_fee is only available for flat-fee matters")
        else:
            self._flat_fee = None
        self._rate_overrides: dict[Role, Decimal] = {}

    @property
    def id(self) -> str:
        return self._id

    @property
    def billing_type(self) -> BillingType:
        return self._billing_type

    @property
    def flat_fee(self) -> Decimal | None:
        return self._flat_fee

    def set_rate_override(self, role: Role | str, rate: DecimalInput) -> None:
        if self.billing_type is BillingType.FLAT_FEE:
            raise ValueError("rate overrides are only available for hourly matters")
        self._rate_overrides[Role(role)] = _nonnegative_decimal(rate, "hourly rate")

    def effective_hourly_rate(self, role: Role | str) -> Decimal:
        if self.billing_type is BillingType.FLAT_FEE:
            raise ValueError("flat-fee matters have no hourly rate")
        role = Role(role)
        return self._rate_overrides.get(role, DEFAULT_HOURLY_RATES[role])

    def hourly_charge(self, entry: TimeEntry) -> Decimal:
        if entry.matter_id != self.id:
            raise ValueError("entry belongs to a different matter")
        rate = self.effective_hourly_rate(entry.role)
        tenths = Decimal(entry.billable_tenths)
        # Preserve every digit of the product until rounding the line charge.
        precision = len(rate.as_tuple().digits) + len(tenths.as_tuple().digits)
        with localcontext(Context(prec=precision)):
            amount = (rate * tenths).scaleb(-1)
        return _round_usd(amount)


def _discount_percent(value: DecimalInput) -> Decimal:
    percent = _nonnegative_decimal(value, "discount percent")
    if percent > 100:
        raise ValueError("discount percent must be between 0 and 100")
    return percent


@dataclass(frozen=True, slots=True)
class InvoiceAmounts:
    """Amounts calculated at a point in time using the matter's current rates."""

    line_amounts: tuple[Decimal, ...]
    subtotal: Decimal
    discount_percent: Decimal
    discount_amount: Decimal
    total: Decimal

    @classmethod
    def calculate(
        cls,
        matter: Matter,
        entries: tuple[TimeEntry, ...],
        discount_percent: DecimalInput = 0,
    ) -> "InvoiceAmounts":
        percent = _discount_percent(discount_percent)
        if len({entry.id for entry in entries}) != len(entries):
            raise ValueError("invoice contains a duplicate time entry")
        if matter.billing_type is BillingType.FLAT_FEE:
            if any(entry.matter_id != matter.id for entry in entries):
                raise ValueError("entry belongs to a different matter")
            flat_fee = matter.flat_fee
            assert flat_fee is not None
            line_amounts = ()
            charges = (flat_fee,)
        else:
            line_amounts = tuple(matter.hourly_charge(entry) for entry in entries)
            charges = line_amounts

        # Allow for carries in the sum and every digit of the percentage factor.
        largest_charge = max((len(charge.as_tuple().digits) for charge in charges), default=1)
        discount_places = max(0, -percent.as_tuple().exponent) if percent else 0
        precision = largest_charge + len(str(len(charges))) + discount_places + 3
        with localcontext(Context(prec=precision)):
            subtotal = sum(charges, Decimal("0.00"))
            if percent:
                factor = (Decimal(100) - percent).scaleb(-2)
                total = _round_usd(subtotal * factor)
            else:
                total = subtotal
            # Round the total once, then derive the discount so the amounts reconcile.
            discount_amount = subtotal - total
        return cls(line_amounts, subtotal, percent, discount_amount, total)


class InvoiceStatus(str, Enum):
    DRAFT = "draft"
    FINALIZED = "finalized"
    VOIDED = "voided"
    DISCARDED = "discarded"


@dataclass(frozen=True, slots=True)
class _IssuedInvoice:
    number: str
    entries: Mapping[UUID, TimeEntry]
    amounts: InvoiceAmounts


class Invoice:
    """Invoice state and amounts. Mutations are reserved for BillingBook."""

    def __init__(self, matter: Matter, *, discount_percent: DecimalInput = 0) -> None:
        self._matter = matter
        self._discount_percent = _discount_percent(discount_percent)
        self._draft_entries: dict[UUID, TimeEntry] = {}
        self._status = InvoiceStatus.DRAFT
        self._issued: _IssuedInvoice | None = None

    @property
    def status(self) -> InvoiceStatus:
        return self._status

    @property
    def number(self) -> str | None:
        return self._issued.number if self._issued is not None else None

    @property
    def matter_id(self) -> str:
        return self._matter.id

    @property
    def discount_percent(self) -> Decimal:
        return self._discount_percent

    @property
    def entries(self) -> tuple[TimeEntry, ...]:
        return tuple(self._entry_index.values())

    def contains_entry(self, entry_id: UUID) -> bool:
        return entry_id in self._entry_index

    @property
    def _entry_index(self) -> Mapping[UUID, TimeEntry]:
        return self._issued.entries if self._issued is not None else self._draft_entries

    @property
    def amounts(self) -> InvoiceAmounts:
        if self._issued is not None:
            return self._issued.amounts
        return InvoiceAmounts.calculate(self._matter, self.entries, self.discount_percent)

    def _add_entry(self, entry: TimeEntry) -> None:
        self._require_draft()
        if entry.matter_id != self.matter_id:
            raise ValueError("entry belongs to a different matter")
        if self.contains_entry(entry.id):
            raise ValueError("invoice already contains this time entry")
        self._draft_entries[entry.id] = entry

    def _remove_entry(self, entry_id: UUID) -> None:
        self._require_draft()
        if not self.contains_entry(entry_id):
            raise ValueError("invoice does not contain this time entry")
        del self._draft_entries[entry_id]

    def _set_discount(self, percent: DecimalInput) -> None:
        self._require_draft()
        self._discount_percent = _discount_percent(percent)

    def _finalize(self, number: str) -> None:
        self._require_draft()
        # Copy before wrapping so a shallow copy of the draft cannot alter the issued index.
        entries = MappingProxyType(self._draft_entries.copy())
        if self._matter.billing_type is BillingType.HOURLY and not entries:
            raise ValueError("an hourly invoice needs at least one time entry")
        amounts = InvoiceAmounts.calculate(self._matter, tuple(entries.values()), self.discount_percent)
        self._issued = _IssuedInvoice(number, entries, amounts)
        self._draft_entries = {}
        self._status = InvoiceStatus.FINALIZED

    def _void(self) -> None:
        if self.status is not InvoiceStatus.FINALIZED:
            raise ValueError("only finalized invoices can be voided")
        self._status = InvoiceStatus.VOIDED

    def _discard(self) -> None:
        self._require_draft()
        self._status = InvoiceStatus.DISCARDED

    def _require_draft(self) -> None:
        if self.status is not InvoiceStatus.DRAFT:
            raise ValueError("only draft invoices can be changed")


class BillingBook:
    """In-memory billing records for one firm and their public mutation API."""

    def __init__(
        self,
        *,
        billing_timezone: tzinfo = timezone.utc,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not isinstance(billing_timezone, tzinfo):
            raise ValueError("billing_timezone must be an explicit timezone")
        self._billing_timezone = billing_timezone
        self._clock = clock if clock is not None else lambda: datetime.now(timezone.utc)
        self._matters: dict[str, Matter] = {}
        self._entries: dict[UUID, TimeEntry] = {}
        self._invoices: set[Invoice] = set()
        self._last_sequence: dict[int, int] = {}
        self._lock = Lock()

    def register_matter(self, matter: Matter) -> None:
        with self._lock:
            if matter.id in self._matters:
                raise ValueError(f"matter already registered: {matter.id}")
            self._matters[matter.id] = matter

    def register_entry(self, entry: TimeEntry) -> None:
        with self._lock:
            if entry.matter_id not in self._matters:
                raise ValueError(f"unknown matter: {entry.matter_id}")
            if entry.id in self._entries:
                raise ValueError(f"time entry already registered: {entry.id}")
            self._entries[entry.id] = entry

    def create_draft(self, matter_id: str, *, discount_percent: DecimalInput = 0) -> Invoice:
        with self._lock:
            matter = self._matters.get(matter_id)
            if matter is None:
                raise ValueError(f"unknown matter: {matter_id}")
            if matter.billing_type is BillingType.FLAT_FEE and any(
                invoice.matter_id == matter_id for invoice in self._active_invoices()
            ):
                raise ValueError("flat-fee matter already has an active invoice")
            invoice = Invoice(matter, discount_percent=discount_percent)
            self._invoices.add(invoice)
            return invoice

    def add_entry(self, invoice: Invoice, entry_id: UUID) -> None:
        with self._lock:
            self._require_invoice(invoice)
            entry = self._entries.get(entry_id)
            if entry is None:
                raise ValueError(f"unknown time entry: {entry_id}")
            if any(
                other is not invoice and other.contains_entry(entry_id)
                for other in self._active_invoices()
            ):
                raise ValueError("time entry is already reserved by another active invoice")
            invoice._add_entry(entry)

    def remove_entry(self, invoice: Invoice, entry_id: UUID) -> None:
        with self._lock:
            self._require_invoice(invoice)
            invoice._remove_entry(entry_id)

    def set_discount(self, invoice: Invoice, percent: DecimalInput) -> None:
        with self._lock:
            self._require_invoice(invoice)
            invoice._set_discount(percent)

    def discard(self, invoice: Invoice) -> None:
        with self._lock:
            self._require_invoice(invoice)
            invoice._discard()

    def finalize(self, invoice: Invoice) -> str:
        with self._lock:
            self._require_invoice(invoice)
            issued_at = self._clock()
            if not isinstance(issued_at, datetime) or issued_at.utcoffset() is None:
                raise ValueError("billing clock must return a timezone-aware datetime")
            year = issued_at.astimezone(self._billing_timezone).year
            sequence = self._last_sequence.get(year, 0) + 1
            number = f"INV-{year:04d}-{sequence:04d}"
            invoice._finalize(number)
            self._last_sequence[year] = sequence
            return number

    def void(self, invoice: Invoice) -> None:
        with self._lock:
            self._require_invoice(invoice)
            invoice._void()

    def _require_invoice(self, invoice: Invoice) -> None:
        if invoice not in self._invoices:
            raise ValueError("invoice does not belong to this billing book")

    def _active_invoices(self) -> Iterator[Invoice]:
        return (
            invoice
            for invoice in self._invoices
            if invoice.status in (InvoiceStatus.DRAFT, InvoiceStatus.FINALIZED)
        )
