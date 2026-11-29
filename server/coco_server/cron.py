"""Schedule triggers: cron expressions, intervals and one-off times, with time zones.

A trigger is one string:

    */15 9-17 * * mon-fri     standard 5-field cron: minute hour day-of-month month day-of-week
    @hourly @daily @weekly    shortcuts (also @midnight, @monthly, @yearly / @annually)
    @every 90m                a fixed interval: s, m, h or d units, combinable (`@every 1h30m`), at least 1 minute
    @once 2026-12-24 18:00    a single run at that local time

Cron fields accept `*`, lists (`1,15`), ranges (`1-5`), steps (`*/10`, `0-30/5`), month names (`jan`) and day
names (`mon`; 0 and 7 are Sunday). As in classic cron, when both day-of-month and day-of-week are restricted, a
day matches if either matches. Times are wall-clock times in the schedule's time zone: a time skipped by a
daylight-saving change runs at the first moment after the gap, and a repeated hour runs once.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

UTC = dt.timezone.utc

SHORTCUTS = {
    "@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *", "@monthly": "0 0 1 * *", "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *", "@midnight": "0 0 * * *", "@hourly": "0 * * * *",
}
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
DAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]
DAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
               "November", "December"]
# (name, low, high, names)
FIELDS = [("minute", 0, 59, None), ("hour", 0, 23, None), ("day of month", 1, 31, None),
          ("month", 1, 12, MONTHS), ("day of week", 0, 7, DAYS)]
UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


class TriggerError(ValueError):
    """An invalid trigger or time zone; the message says what to fix."""


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        raise TriggerError(f"unknown time zone `{name}`; use a name like Europe/Amsterdam or UTC") from None


def local_zone_name() -> str:
    """This machine's IANA time zone name, or UTC when it cannot be found."""
    import os
    tz = os.environ.get("TZ")
    if tz and "/" in tz:
        return tz.lstrip(":")
    try:
        target = os.path.realpath("/etc/localtime")
        m = re.search(r"zoneinfo/(.+)$", target)
        if m:
            zone(m.group(1))
            return m.group(1)
    except (OSError, TriggerError):
        pass
    return "UTC"


# ---------------------------------------------------------------- cron fields
def _value(tok: str, low: int, high: int, names: list[str] | None, field: str) -> int:
    t = tok.lower()
    if names and t[:3] in names and t.isalpha():
        v = names.index(t[:3]) + (1 if field == "month" else 0)
    elif t.isdigit():
        v = int(t)
    else:
        raise TriggerError(f"`{tok}` is not a valid {field}")
    if not low <= v <= high:
        raise TriggerError(f"{field} must be between {low} and {high}, got {v}")
    return v


def _field(text: str, low: int, high: int, names: list[str] | None, field: str) -> tuple[set[int], bool]:
    """The values a cron field allows, and whether it is unrestricted (`*`)."""
    out: set[int] = set()
    star = False
    for part in text.split(","):
        if not part:
            raise TriggerError(f"empty item in {field} `{text}`")
        rng, _, step_s = part.partition("/")
        step = 1
        if step_s:
            if not step_s.isdigit() or int(step_s) == 0:
                raise TriggerError(f"step in {field} must be a positive number, got `{step_s}`")
            step = int(step_s)
        if rng == "*":
            a, b = low, high
            star = star or not step_s
        elif "-" in rng:
            x, _, y = rng.partition("-")
            a, b = _value(x, low, high, names, field), _value(y, low, high, names, field)
            if a > b:
                raise TriggerError(f"range {rng} in {field} goes backwards")
        else:
            a = _value(rng, low, high, names, field)
            b = high if step_s else a
        out.update(range(a, b + 1, step))
    return out, star


@dataclass(frozen=True)
class Cron:
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]  # 0 = Sunday
    dom_star: bool
    dow_star: bool

    @classmethod
    def parse(cls, expr: str) -> "Cron":
        parts = expr.split()
        if len(parts) != 5:
            raise TriggerError(f"a cron expression has 5 fields (minute hour day month weekday), got {len(parts)}")
        vals = [_field(p, lo, hi, names, name) for p, (name, lo, hi, names) in zip(parts, FIELDS)]
        weekdays = frozenset(d % 7 for d in vals[4][0])
        return cls(frozenset(vals[0][0]), frozenset(vals[1][0]), frozenset(vals[2][0]), frozenset(vals[3][0]),
                   weekdays, vals[2][1], vals[4][1])

    def day_matches(self, d: dt.date) -> bool:
        dom = d.day in self.days
        dow = (d.isoweekday() % 7) in self.weekdays
        if self.dom_star or self.dow_star:
            return dom and dow
        return dom or dow

    def next_wall(self, wall: dt.datetime) -> dt.datetime:
        """The first matching wall time strictly after `wall` (naive)."""
        t = wall.replace(second=0, microsecond=0) + dt.timedelta(minutes=1)
        limit = t + dt.timedelta(days=366 * 8)
        while t < limit:
            if t.month not in self.months:
                t = (t.replace(day=1, hour=0, minute=0) + dt.timedelta(days=32)).replace(day=1)
                continue
            if not self.day_matches(t.date()):
                t = t.replace(hour=0, minute=0) + dt.timedelta(days=1)
                continue
            if t.hour not in self.hours:
                t = t.replace(minute=0) + dt.timedelta(hours=1)
                continue
            if t.minute not in self.minutes:
                t += dt.timedelta(minutes=1)
                continue
            return t
        raise TriggerError("this cron expression never matches a real date")


# ---------------------------------------------------------------- triggers
@dataclass(frozen=True)
class Trigger:
    kind: str                     # cron | every | once
    text: str
    cron: Cron | None = None
    every: dt.timedelta | None = None
    at: dt.datetime | None = None  # naive local wall time for `once`


def _parse_every(spec: str) -> dt.timedelta:
    spec = spec.replace(" ", "").lower()
    parts = re.findall(r"(\d+)([smhd])", spec)
    if not parts or "".join(n + u for n, u in parts) != spec:
        raise TriggerError(f"`@every {spec}` needs a duration like 30m, 2h or 1h30m (units s, m, h, d)")
    seconds = sum(int(n) * UNIT_SECONDS[u] for n, u in parts)
    if seconds < 60:
        raise TriggerError("the shortest interval is 1 minute")
    return dt.timedelta(seconds=seconds)


def _parse_once(spec: str) -> dt.datetime:
    s = spec.strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt)
        except ValueError:
            pass
    raise TriggerError(f"`@once {spec.strip()}` needs a local date and time like 2026-12-24 18:00")


def parse(text: str) -> Trigger:
    t = " ".join((text or "").split())
    if not t:
        raise TriggerError("the trigger is empty; use a cron expression, @daily, @every 15m or @once <date time>")
    low = t.lower()
    if low in SHORTCUTS:
        return Trigger("cron", t, cron=Cron.parse(SHORTCUTS[low]))
    if low.startswith("@every"):
        return Trigger("every", t, every=_parse_every(t[6:]))
    if low.startswith("@once"):
        return Trigger("once", t, at=_parse_once(t[5:]))
    if t.startswith("@"):
        raise TriggerError(f"unknown shortcut `{t.split()[0]}`; use @hourly, @daily, @weekly, @monthly, @yearly, "
                           "@every or @once")
    return Trigger("cron", t, cron=Cron.parse(t))


def _to_instant(wall: dt.datetime, tz: ZoneInfo) -> dt.datetime:
    """A wall time as an aware UTC instant. Times inside a DST gap move to the moment after the gap."""
    aware = wall.replace(tzinfo=tz, fold=0)
    return aware.astimezone(UTC)


def next_run(trigger: Trigger, tz_name: str, after: dt.datetime, anchor: dt.datetime | None = None) -> dt.datetime | None:
    """The next fire time (aware, UTC) strictly after `after`, or None when there is none (a past `@once`).

    `anchor` is where an `@every` interval counts from (its previous planned time or creation time).
    """
    tz = zone(tz_name)
    after = after.astimezone(UTC)
    if trigger.kind == "once":
        at = _to_instant(trigger.at, tz)  # type: ignore[arg-type]
        return at if at > after else None
    if trigger.kind == "every":
        step = trigger.every  # type: ignore[assignment]
        base = (anchor or after).astimezone(UTC)
        if base > after:
            return base
        n = (after - base) // step + 1
        return base + n * step
    wall = after.astimezone(tz).replace(tzinfo=None)
    for _ in range(10):
        wall = trigger.cron.next_wall(wall)  # type: ignore[union-attr]
        inst = _to_instant(wall, tz)
        if inst > after:
            return inst
    return None  # pragma: no cover


def upcoming(text: str, tz_name: str, count: int = 5, after: dt.datetime | None = None,
             anchor: dt.datetime | None = None) -> list[dt.datetime]:
    trig = parse(text)
    out: list[dt.datetime] = []
    t = after or dt.datetime.now(UTC)
    for _ in range(count):
        nxt = next_run(trig, tz_name, t, anchor=anchor if trig.kind == "every" else None)
        if nxt is None:
            break
        out.append(nxt)
        t = nxt
        if trig.kind == "every":
            anchor = nxt
    return out


# ---------------------------------------------------------------- plain-English description
def _list(vals: list[str]) -> str:
    return vals[0] if len(vals) == 1 else ", ".join(vals[:-1]) + " and " + vals[-1]


def _ranges(vals: list[int]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for v in sorted(vals):
        if out and v == out[-1][1] + 1:
            out[-1] = (out[-1][0], v)
        else:
            out.append((v, v))
    return out


def _named(vals: frozenset[int], names: list[str], offset: int = 0) -> str:
    parts = []
    for a, b in _ranges(list(vals)):
        if b - a >= 2:
            parts.append(f"{names[a - offset]} to {names[b - offset]}")
        else:
            parts.extend(names[v - offset] for v in range(a, b + 1))
    return _list(parts)


def _step_of(vals: frozenset[int], low: int, high: int) -> int | None:
    s = sorted(vals)
    if len(s) < 2 or s[0] != low:
        return None
    step = s[1] - s[0]
    return step if s == list(range(low, high + 1, step)) else None


def describe(text: str) -> str:
    """A short English description: `At 09:00, Monday to Friday`."""
    trig = parse(text)
    if trig.kind == "every":
        secs = int(trig.every.total_seconds())  # type: ignore[union-attr]
        parts = []
        for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60), ("second", 1)):
            n, secs = divmod(secs, size)
            if n:
                parts.append(f"{n} {unit}{'s' if n > 1 else ''}")
        return "Every " + " ".join(parts)
    if trig.kind == "once":
        return "Once, on " + trig.at.strftime("%a %d %b %Y at %H:%M")  # type: ignore[union-attr]
    c = trig.cron
    assert c is not None
    all_min, all_hours = len(c.minutes) == 60, len(c.hours) == 24
    # time of day
    if all_min and all_hours:
        when = "Every minute"
    elif all_hours and _step_of(c.minutes, 0, 59):
        when = f"Every {_step_of(c.minutes, 0, 59)} minutes"
    elif all_hours and len(c.minutes) == 1:
        m = next(iter(c.minutes))
        when = "Every hour" + (f", at {m} minutes past" if m else "")
    elif len(c.minutes) == 1 and len(c.hours) <= 6:
        m = next(iter(c.minutes))
        when = "At " + _list([f"{h:02d}:{m:02d}" for h in sorted(c.hours)])
    else:
        mins = ("every minute" if all_min else
                f"every {_step_of(c.minutes, 0, 59)} minutes" if _step_of(c.minutes, 0, 59) else
                "at minute " + _list([str(m) for m in sorted(c.minutes)]))
        hours = "" if all_hours else ", " + ("between " + _list(
            [f"{a:02d}:00 and {b:02d}:59" for a, b in _ranges(list(c.hours))]) if len(c.hours) > 1 else
            f"during hour {next(iter(c.hours)):02d}")
        when = mins[0].upper() + mins[1:] + hours
    # days
    days = []
    if not c.dom_star:
        days.append("on day " + _list([str(d) for d in sorted(c.days)]) + " of the month")
    if not c.dow_star:
        wd = c.weekdays
        named = _named(wd, DAY_NAMES)
        days.append("on weekends" if wd == frozenset({0, 6}) else named if " to " in named else "on " + named)
    day_text = (" or " if (not c.dom_star and not c.dow_star) else "").join(days)
    month_text = "" if len(c.months) == 12 else "in " + _named(c.months, MONTH_NAMES, offset=1)
    tail = ", ".join(p for p in (day_text, month_text) if p)
    return when + (", " + tail if tail else "")
