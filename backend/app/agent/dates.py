"""Turn date phrases into real dates. The LLM only copies out the phrase; this does the maths."""
import calendar
import re
from datetime import date, timedelta
from typing import Literal, NamedTuple

Direction = Literal["past", "future"]


class DateRange(NamedTuple):
    start: date
    end: date


_WEEKDAYS = {name.lower(): i for i, name in enumerate(calendar.day_name)}
_WEEKDAYS |= {name.lower(): i for i, name in enumerate(calendar.day_abbr)}
_WEEKDAYS |= {"tues": 1, "weds": 2, "thur": 3, "thurs": 3}
_MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
_MONTHS |= {name.lower(): i for i, name in enumerate(calendar.month_abbr) if name}
_MONTHS["sept"] = 9
_COUNTS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten".split()
)} | {"a": 1, "an": 1, "a couple of": 2}

_DAY = r"(?P<day>\d{1,2})(?:st|nd|rd|th)?"
_MONTH = rf"(?P<month>{'|'.join(sorted(_MONTHS, key=len, reverse=True))})"
_YEAR = r"(?:,?\s+(?P<year>\d{4}))?"
_WEEKDAY = rf"(?P<weekday>{'|'.join(sorted(_WEEKDAYS, key=len, reverse=True))})"
_COUNT = rf"(?P<count>\d{{1,3}}|{'|'.join(sorted(_COUNTS, key=len, reverse=True))})"
_FIXED = {
    "today": 0, "tomorrow": 1, "day after tomorrow": 2, "yesterday": -1,
    "day before yesterday": -2,
}


def _make(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _day(value: date | None) -> DateRange | None:
    return DateRange(value, value) if value else None


def _without_year(month: int, day: int, when: Direction, today: date) -> date | None:
    """The nearest such date in the given direction. Looks ahead far enough for 29 February."""
    step = 1 if when == "future" else -1
    for offset in range(0, 9):
        found = _make(today.year + step * offset, month, day)
        if found and (found >= today if when == "future" else found <= today):
            return found
    return None


def _month(year: int, month: int) -> DateRange:
    return DateRange(date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1]))


def _clip(found: DateRange, when: Direction, today: date) -> DateRange:
    """For a period we are inside, keep only the part that is meant."""
    if found.start <= today <= found.end:
        return DateRange(today, found.end) if when == "future" else DateRange(found.start, today)
    return found


def _weekday(match: re.Match, when: Direction, today: date) -> date:
    target = _WEEKDAYS[match["weekday"]]
    monday = today - timedelta(today.weekday())
    which = match["which"]
    if match["week"]:
        return monday + timedelta({"last": -7, "this": 0, "next": 7}[match["week"]] + target)
    if which == "next":
        return monday + timedelta(7 + target)
    if which == "this":
        return monday + timedelta(target)
    if which == "last" or when == "past":
        return today - timedelta((today.weekday() - target - 1) % 7 + 1)
    return today + timedelta((target - today.weekday() - 1) % 7 + 1)


def _period(which: str, unit: str, when: Direction, today: date) -> DateRange:
    offset = {"this": 0, "next": 1, "last": -1}[which]
    monday = today - timedelta(today.weekday()) + timedelta(7 * offset)
    if unit == "week":
        found = DateRange(monday, monday + timedelta(4))  # the working week
    elif unit == "weekend":
        found = DateRange(monday + timedelta(5), monday + timedelta(6))
    elif unit == "month":
        months = today.year * 12 + today.month - 1 + offset
        found = _month(months // 12, months % 12 + 1)
    else:
        year = today.year + offset
        found = DateRange(date(year, 1, 1), date(year, 12, 31))
    return _clip(found, when, today)


def _single(text: str, when: Direction, today: date) -> DateRange | None:
    def match(pattern: str) -> re.Match | None:
        return re.fullmatch(pattern, text)

    if text in _FIXED:
        return _day(today + timedelta(_FIXED[text]))
    if m := match(r"(\d{4})-(\d{1,2})-(\d{1,2})"):
        return _day(_make(int(m[1]), int(m[2]), int(m[3])))
    if m := match(r"(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{4}|\d{2}))?"):  # day first, as in India
        day, month = int(m[1]), int(m[2])
        if not m[3]:
            return _day(_without_year(month, day, when, today))
        return _day(_make(int(m[3]) + (2000 if len(m[3]) == 2 else 0), month, day))
    if m := match(rf"{_DAY}(?:\s+of)?\s+{_MONTH}{_YEAR}") or match(rf"{_MONTH}\s+{_DAY}{_YEAR}"):
        day, month = int(m["day"]), _MONTHS[m["month"]]
        if m["year"]:
            return _day(_make(int(m["year"]), month, day))
        return _day(_without_year(month, day, when, today))
    if m := match(r"(\d{1,2})(?:st|nd|rd|th)(?: of)?(?: (this|next|last) month)?"):
        months = today.year * 12 + today.month - 1
        if m[2]:
            months += {"this": 0, "next": 1, "last": -1}[m[2]]
            return _day(_make(months // 12, months % 12 + 1, int(m[1])))
        for offset in range(0, 12):  # skips months that have no such day
            month = months + (offset if when == "future" else -offset)
            found = _make(month // 12, month % 12 + 1, int(m[1]))
            if found and (found >= today if when == "future" else found <= today):
                return _day(found)
        return None
    if m := match(rf"(?:(?P<which>this|next|last|coming)\s+)?{_WEEKDAY}"
                  r"(?:(?: of)? (?P<week>this|next|last) week)?"):
        return _day(_weekday(m, when, today))
    if m := match(rf"{_WEEKDAY},? (?P<rest>\S*\d.*)"):  # "Mon 21 Dec": the two must agree
        found = _single(m["rest"], when, today)
        return found if found and found.start.weekday() == _WEEKDAYS[m["weekday"]] else None
    if m := match(r"(this|next|last) (weekend|week|month|year)"):
        return _period(m[1], m[2], when, today)
    if match(r"week after next"):
        monday = today + timedelta(14 - today.weekday())
        return DateRange(monday, monday + timedelta(4))
    if m := match(rf"(?:in|after) {_COUNT} (?P<unit>day|week)s?") or match(
        rf"{_COUNT} (?P<unit>day|week)s? (?P<back>ago|from now|from today|later)"
    ):
        count = _COUNTS[m["count"]] if m["count"] in _COUNTS else int(m["count"])
        count *= 7 if m["unit"] == "week" else 1
        return _day(today + timedelta(-count if m.groupdict().get("back") == "ago" else count))
    if m := match(rf"{_MONTH}{_YEAR}"):
        month = _MONTHS[m["month"]]
        if m["year"]:
            return _month(int(m["year"]), month)
        year = today.year
        if when == "future" and month < today.month:
            year += 1
        elif when == "past" and month > today.month:
            year -= 1
        return _clip(_month(year, month), when, today)
    return None


def _weekdays_between(first: DateRange, last: DateRange) -> bool:
    days = (last.start - first.end).days
    return any((first.end + timedelta(n)).weekday() < 5 for n in range(1, days))


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip(" .,!?'\"")
    return re.sub(r"^(?:(?:on|from|starting|since|during|for|the|by|of)\s+)+", "", text)


def resolve(text: str, when: Direction, today: date) -> DateRange | None:
    """Dates for a phrase such as "next week" or "21 to 23 Dec". None if it is not understood.

    `when` says whether the phrase looks back (expenses) or ahead (leave).
    """
    text = _clean(text)
    try:
        if found := _single(text, when, today):
            return found
        between = text.startswith("between ")
        text = text.removeprefix("between ")
        separate = " and " in text and not between  # "Monday and Wednesday" is not a period
        parts = re.split(r"\s+(?:to|till|until|through|and)\s+|\s*[–—]\s*|\s+-\s+", text)
        if len(parts) == 1:
            parts = re.split(r"(?<=\d)-(?=\d)", text)  # "21-23 dec"
        if len(parts) != 2:
            return None
        left, right = _clean(parts[0]), _clean(parts[1])
        if re.fullmatch(_WEEKDAY, left) and (m := re.search(r"(?: of)? \w+ week$", right)):
            left += m[0]  # "Thursday and Friday next week"
        number = r"\d{1,2}(?:st|nd|rd|th)?"
        if re.fullmatch(number, left):  # "21 to 23 dec"
            left += re.sub(rf"^{number}", "", right)
        elif re.fullmatch(number, right) and (m := re.match(rf"{_MONTH}\b", left)):
            right = f"{m['month']} {right}"  # "dec 21 to 23"
        first, last = _single(left, when, today), _single(right, when, today)
        if first and last and last.end < first.start:  # "Friday to Monday"
            last = _single(right, "future", first.start)
    except (OverflowError, ValueError):  # a date outside what Python supports
        return None
    if not first or not last or last.end < first.start:
        return None
    if separate and _weekdays_between(first, last):
        return None
    return DateRange(first.start, last.end)


_PAST = re.compile(r"\b(?:was|were|had|ago|last|yesterday|paid|spent|claim|expense)\b", re.IGNORECASE)
_CLAIM = re.compile(r"\b(?:claims?|expenses?|receipts?|paid|spent)\b", re.IGNORECASE)
_LEAVE = re.compile(r"\b(?:leaves?|holidays?|vacation|off)\b", re.IGNORECASE)
_TOPIC = re.compile(f"{_CLAIM.pattern}|{_LEAVE.pattern}", re.IGNORECASE)
_NEW_PART = re.compile(r"\b(?:and|also|then)\b|[,;]|\.\s", re.IGNORECASE)
_LONGEST_PHRASE = 9  # words, as in "from 21 December 2026 to 23 December 2026"


def _by_topic(before: str, after: str) -> Direction:
    """Which way a date looks when the message is about both a claim and leave.

    In "claim this receipt and apply for leave on 28 Dec", the date belongs to the leave. The
    topic in the same part of the message decides, or else the closest one.
    """
    same_before, same_after = _NEW_PART.split(before)[-1], _NEW_PART.split(after)[0]
    for text, closest in ((same_before, -1), (same_after, 0), (before, -1), (after, 0)):
        if topics := _TOPIC.findall(text):
            return "future" if _LEAVE.fullmatch(topics[closest]) else "past"
    return "past"


def find_dates(text: str, today: date) -> dict[str, DateRange]:
    """Every date phrase in a sentence, to catch any that the LLM left out of its list."""
    when: Direction = "past" if _PAST.search(text) else "future"
    both = _CLAIM.search(text) and _LEAVE.search(text)
    words = text.split()
    found: dict[str, DateRange] = {}
    start = 0
    while start < len(words):
        for end in range(min(len(words), start + _LONGEST_PHRASE), start, -1):
            phrase = _clean(" ".join(words[start:end]))
            # Alone, a short word is more likely "may", "sat" or "march" than a date
            if " " not in phrase and (len(phrase) < 5 or phrase == "march"):
                continue
            if both:
                when = _by_topic(" ".join(words[:start]), " ".join(words[end:]))
            if dates := resolve(phrase, when, today):
                found[phrase] = dates
                start = end - 1
                break
        start += 1
    return found
