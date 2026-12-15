"""Deterministic policy rules. Pure functions: no database, no clock, no LLM.

Callers load limits, balances and holidays from the database and pass them in.
An adjustment is a change made so the request complies; a violation blocks it.
Every limit and clause ID comes from the policy documents, so none are written here.
"""
from collections.abc import Collection, Mapping
from datetime import date, timedelta
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

# Keys for rules that belong to no single leave type or expense category. The caller
# passes the clause for each; a rule the documents do not mention has no citation.
WORKING_DAYS = "working_days"
OVERLAP = "overlap"
RECEIPT_TOTAL = "receipt_total"
MAX_RANGE_DAYS = 366


def show_date(day: date) -> str:
    return f"{day:%a} {day.day} {day:%b %Y}"


def show_period(start: str, end: str) -> str:
    first = show_date(date.fromisoformat(start))
    return first if start == end else f"{first} to {show_date(date.fromisoformat(end))}"


def show_money(amount: Decimal | str) -> str:
    """₹2,500, with paise only when there are any."""
    return f"₹{Decimal(amount):,.2f}".removesuffix(".00")


class CitedRule(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)
    clause_id: str
    field_clauses: dict[str, str] = {}

    def clause_for(self, field: str) -> str:
        return self.field_clauses.get(field, self.clause_id)


class LeaveTypeRule(CitedRule):
    code: str
    max_consecutive: int | None  # None = no limit
    min_notice_days: int
    notice_in_working_days: bool = False  # otherwise calendar days
    apply_within_days: int | None = None  # working days after returning; None = only in advance
    fallback_code: str | None = None


class ExpenseRule(CitedRule):
    category: str
    limit: Decimal
    per: str
    receipt_required_above: Decimal
    max_age_days: int | None  # None = no deadline


class RuleNote(BaseModel):
    message: str
    clause_id: str | None = None


class LeaveItem(BaseModel):
    leave_type: str
    start: date
    end: date
    days: int


class RuleResult(BaseModel):
    adjustments: list[RuleNote] = []
    violations: list[RuleNote] = []

    @property
    def ok(self) -> bool:
        return not self.violations

    @property
    def clause_ids(self) -> list[str]:
        """Every clause involved, in order, without duplicates."""
        notes = self.adjustments + self.violations
        return list(dict.fromkeys(n.clause_id for n in notes if n.clause_id))


class LeaveResult(RuleResult):
    items: list[LeaveItem] = []  # when not ok, only the days that could be covered
    total_days: int = 0


class ExpenseResult(RuleResult):
    claimed: Decimal
    eligible: Decimal = Decimal(0)
    flagged: Decimal = Decimal(0)


def available(ledger: Mapping[str, int], pending: Mapping[str, int]) -> dict[str, int]:
    """Days free to book per leave type: ledger balance minus pending requests."""
    return {code: total - pending.get(code, 0) for code, total in ledger.items()}


def is_working_day(day: date, holidays: Collection[date]) -> bool:
    return day.weekday() < 5 and day not in holidays


def working_days(start: date, end: date, holidays: Collection[date]) -> list[date]:
    span = (end - start).days + 1
    return [d for d in (start + timedelta(n) for n in range(span)) if is_working_day(d, holidays)]


def count_working_days(start: date, end: date, holidays: Collection[date]) -> int:
    return len(working_days(start, end, holidays))


def check_notice(
    rule: LeaveTypeRule, day: date, end: date, today: date, holidays: Collection[date]
) -> RuleNote | None:
    """Whether `day` can still be applied for. `end` is the last day of the whole absence."""
    if day < today:
        if rule.apply_within_days is None:
            return RuleNote(
                message=f"{rule.code} cannot be applied for after the day has passed "
                        f"({show_date(day)}).",
                clause_id=rule.clause_for("min_notice_days"),
            )
        returned = end + timedelta(1)
        while not is_working_day(returned, holidays):
            returned += timedelta(1)
        if count_working_days(returned + timedelta(1), today, holidays) <= rule.apply_within_days:
            return None
        return RuleNote(
            message=f"{rule.code} must be applied for within {rule.apply_within_days} working "
                    "day(s) of returning to work.",
            clause_id=rule.clause_for("apply_within_days"),
        )
    if rule.notice_in_working_days:
        given, unit = count_working_days(today, day - timedelta(1), holidays), "working day(s)"
    else:
        given, unit = (day - today).days, "day(s)"
    if given >= rule.min_notice_days:
        return None
    return RuleNote(
        message=f"{rule.code} needs at least {rule.min_notice_days} {unit} notice before "
                f"{show_date(day)}.",
        clause_id=rule.clause_for("min_notice_days"),
    )


def split_leave(
    requested_type: str,
    start: date,
    end: date,
    *,
    leave_types: Mapping[str, LeaveTypeRule],
    balances: Mapping[str, int],
    holidays: Collection[date],
    today: date,
    booked: Mapping[date, str] | None = None,
    clauses: Mapping[str, str] | None = None,
) -> LeaveResult:
    """Cover the range with the requested type, moving to its fallback when a limit is hit.

    `booked` maps each working day already on a pending or approved request to its leave
    type. It blocks overlaps, and counts towards max_consecutive so the limit cannot be
    avoided by filing two back-to-back requests.
    """
    result = LeaveResult()
    booked = booked or {}
    clauses = clauses or {}
    working_days_clause = clauses.get(WORKING_DAYS)

    def violate(message: str, clause_id: str | None = None) -> LeaveResult:
        result.violations.append(RuleNote(message=message, clause_id=clause_id))
        return result

    if requested_type not in leave_types:
        return violate(f"The policy has no leave type '{requested_type}'.")
    if end < start:
        return violate("The end date is before the start date.")
    if (end - start).days >= MAX_RANGE_DAYS:
        return violate("A single request cannot span more than a year.")

    days = working_days(start, end, holidays)
    result.total_days = len(days)
    if not days:
        return violate("The range has no working days, so no leave is needed.", working_days_clause)
    overlap = [d for d in days if d in booked]
    if overlap:
        listed = ", ".join(show_date(d) for d in overlap)
        return violate(f"You already have leave booked on {listed}.", clauses.get(OVERLAP))

    skipped = sorted(d for d in holidays if start <= d <= end and d.weekday() < 5)
    if skipped:
        listed = ", ".join(show_date(d) for d in skipped)
        result.adjustments.append(RuleNote(
            message=f"Company holiday not counted as leave: {listed}.",
            clause_id=working_days_clause,
        ))

    # Requested type first, then its fallbacks
    chain: list[LeaveTypeRule] = []
    code: str | None = requested_type
    while code and code in leave_types and leave_types[code] not in chain:
        chain.append(leave_types[code])
        code = leave_types[code].fallback_code

    taken = dict(booked)  # day -> type, including days assigned below
    remaining = {rule.code: balances.get(rule.code, 0) for rule in chain}

    def run_length(day: date, code: str) -> int:
        """Length of the unbroken run of `code` that would include `day`."""
        total = 1
        for step in (timedelta(-1), timedelta(1)):
            cursor = day + step
            while taken.get(cursor) == code or not is_working_day(cursor, holidays):
                if taken.get(cursor) == code:
                    total += 1
                cursor += step
        return total

    def blocker(rule: LeaveTypeRule, day: date) -> RuleNote | None:
        """Why this day cannot use this leave type, or None if it can."""
        late = check_notice(rule, day, end, today, holidays)
        if late:
            return late
        if remaining[rule.code] < 1:
            return RuleNote(
                message=f"No {rule.code} balance left.", clause_id=rule.clause_for("quota")
            )
        if rule.max_consecutive is not None and run_length(day, rule.code) > rule.max_consecutive:
            return RuleNote(
                message=f"{rule.code} is limited to {rule.max_consecutive} consecutive working days.",
                clause_id=rule.clause_for("max_consecutive"),
            )
        return None

    # Move forward through the chain only. Going back would allow CL, EL, CL patterns
    # that sidestep the consecutive limit.
    position = 0
    blocked: list[RuleNote] = []
    assigned: list[tuple[date, str]] = []
    for day in days:
        while position < len(chain):
            note = blocker(chain[position], day)
            if note is None:
                break
            blocked.append(note)
            position += 1
        if position == len(chain):
            break
        rule = chain[position]
        taken[day] = rule.code
        remaining[rule.code] -= 1
        assigned.append((day, rule.code))

    for day, code in assigned:
        if result.items and result.items[-1].leave_type == code:
            result.items[-1].end = day
            result.items[-1].days += 1
        else:
            result.items.append(LeaveItem(leave_type=code, start=day, end=day, days=1))

    uncovered = len(days) - len(assigned)
    if uncovered:
        result.violations.extend(blocked)
        result.violations.append(RuleNote(
            message=f"{uncovered} of {len(days)} working day(s) cannot be covered.",
        ))
    elif blocked:
        split = " + ".join(f"{i.days} {i.leave_type}" for i in result.items)
        result.adjustments.extend(
            RuleNote(message=f"{n.message} Adjusted to {split}.", clause_id=n.clause_id)
            for n in blocked
        )
    return result


def check_expense(
    claimed: Decimal,
    rule: ExpenseRule,
    *,
    expense_date: date,
    today: date,
    receipt_amount: Decimal | None,
    has_receipt: bool | None = None,
    already_claimed: Decimal = Decimal(0),
    units: int = 1,
    clauses: Mapping[str, str] | None = None,
) -> ExpenseResult:
    """Cap a claim at the policy limit; the excess is flagged, not silently dropped.

    `receipt_amount` is None when no total was read. Set `has_receipt` when a receipt is
    attached but unreadable, so the approver can check it. `already_claimed` is the eligible
    total for the same category and period, so the cap cannot be avoided by splitting a
    bill. `units` is the number of periods covered, such as hotel nights.
    """
    result = ExpenseResult(claimed=claimed)
    if has_receipt is None:
        has_receipt = receipt_amount is not None

    def violate(message: str, clause_id: str | None = None) -> None:
        result.violations.append(RuleNote(message=message, clause_id=clause_id))

    if claimed <= 0 or units < 1:
        violate("The claimed amount must be more than zero.")
        return result
    if expense_date > today:
        violate("The expense date is in the future.")
    elif rule.max_age_days is not None and (today - expense_date).days > rule.max_age_days:
        violate(
            f"Claims must be submitted within {rule.max_age_days} days of the expense.",
            rule.clause_for("max_age_days"),
        )
    if not has_receipt and claimed > rule.receipt_required_above:
        violate(
            f"A receipt is required for claims above {show_money(rule.receipt_required_above)}.",
            rule.clause_for("receipt_required_above"),
        )
    if result.violations:
        return result

    payable = claimed
    if receipt_amount is not None and claimed > receipt_amount:
        payable = receipt_amount
        result.adjustments.append(RuleNote(
            message=f"Reduced to the receipt total of {show_money(receipt_amount)}.",
            clause_id=(clauses or {}).get(RECEIPT_TOTAL),
        ))

    allowed = max(rule.limit * units - already_claimed, Decimal(0))
    if payable > allowed:
        result.adjustments.append(RuleNote(
            message=(
                f"The {rule.category} limit is {show_money(rule.limit)} per {rule.per}; "
                f"{show_money(allowed)} is payable and {show_money(payable - allowed)} is over "
                f"the limit."
            ),
            clause_id=rule.clause_for("limit"),
        ))
        payable = allowed
    if payable <= 0:
        violate(f"The {rule.category} limit for this {rule.per} is already used.", rule.clause_for("limit"))
    result.eligible = payable
    result.flagged = claimed - payable
    return result
